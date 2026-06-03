import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from flask import (Blueprint, render_template, request,
                   redirect, url_for, flash, jsonify, session)
from admin_portal.utils import admin_required, current_admin
from shared import db
from shared.config import Config

admin_drivers_bp = Blueprint('admin_drivers', __name__)

COMMISSION = Config.PLATFORM_COMMISSION

# ── Driver list ───────────────────────────────────────────────────────────────
@admin_drivers_bp.route('/')
@admin_required
def drivers_list():
    approval = request.args.get('approval', '')
    status   = request.args.get('status', '')
    drivers  = db.find('drivers')
    if approval: drivers = [d for d in drivers if d.get('approval') == approval]
    if status:   drivers = [d for d in drivers if d.get('status')   == status]
    drivers.sort(key=lambda d: d.get('created_at', ''), reverse=True)
    return render_template('admin/drivers.html', drivers=drivers,
                           approval_filter=approval, status_filter=status)

@admin_drivers_bp.route('/<driver_id>/approve', methods=['POST'])
@admin_required
def approve(driver_id):
    db.update_one('drivers', {'_id': driver_id},
                  {'approval': 'approved', 'status': 'online'})
    flash('Driver approved and set online. ✅', 'success')
    return redirect(url_for('admin_drivers.drivers_list'))

@admin_drivers_bp.route('/<driver_id>/reject', methods=['POST'])
@admin_required
def reject(driver_id):
    db.update_one('drivers', {'_id': driver_id},
                  {'approval': 'rejected', 'status': 'offline'})
    flash('Driver rejected.', 'warning')
    return redirect(url_for('admin_drivers.drivers_list'))

@admin_drivers_bp.route('/<driver_id>/suspend', methods=['POST'])
@admin_required
def suspend(driver_id):
    db.update_one('drivers', {'_id': driver_id},
                  {'status': 'offline', 'approval': 'rejected'})
    flash('Driver suspended.', 'warning')
    return redirect(url_for('admin_drivers.drivers_list'))

@admin_drivers_bp.route('/<driver_id>/reinstate', methods=['POST'])
@admin_required
def reinstate(driver_id):
    db.update_one('drivers', {'_id': driver_id},
                  {'status': 'online', 'approval': 'approved'})
    flash('Driver reinstated. ✅', 'success')
    return redirect(url_for('admin_drivers.drivers_list'))

@admin_drivers_bp.route('/api/bulk-approve', methods=['POST'])
@admin_required
def bulk_approve():
    ids = (request.get_json() or {}).get('ids', [])
    for did in ids:
        db.update_one('drivers', {'_id': did},
                      {'approval': 'approved', 'status': 'online'})
    return jsonify({'success': True, 'count': len(ids)})

# ── Driver payment credentials (new page) ─────────────────────────────────────
@admin_drivers_bp.route('/payment-credentials')
@admin_required
def payment_credentials():
    """Admin view of all driver payment credentials for manual verification."""
    drivers = db.find('drivers')
    # Enrich with pending withdrawal + commission info
    result = []
    for d in drivers:
        pending_w = db.find_one('withdrawals', {'driver_id': d['_id'], 'status': 'pending'})
        cash_debts = db.find('commissions', {'driver_id': d['_id'], 'method': 'cash', 'status': 'pending'})
        cash_debt_total = round(sum(float(c.get('commission', 0)) for c in cash_debts), 2)
        result.append({
            **d,
            'pending_withdrawal': pending_w,
            'cash_debt': cash_debt_total,
            'net_payout': round(float(d.get('wallet', 0)) - cash_debt_total, 2),
        })
    result.sort(key=lambda d: float(d.get('wallet', 0)), reverse=True)
    return render_template('admin/driver_credentials.html', drivers=result)

# ── Withdrawals list ──────────────────────────────────────────────────────────
@admin_drivers_bp.route('/withdrawals')
@admin_required
def withdrawals_list():
    status_filter = request.args.get('status', 'pending')
    all_w = db.find('withdrawals')
    if status_filter != 'all':
        all_w = [w for w in all_w if w.get('status') == status_filter]
    all_w.sort(key=lambda w: w.get('created_at', ''), reverse=True)
    pending_count = len([w for w in db.find('withdrawals') if w.get('status') == 'pending'])
    return render_template('admin/withdrawals.html',
                           withdrawals=all_w,
                           status_filter=status_filter,
                           pending_count=pending_count)

# ── Process withdrawal ────────────────────────────────────────────────────────
@admin_drivers_bp.route('/withdrawals/<wid>/process', methods=['POST'])
@admin_required
def process_withdrawal(wid):
    """
    Process a driver withdrawal.
    - If RAZORPAY_X_ACCOUNT is set: auto-transfers via Razorpay X API.
    - If not set: records manual payment with UTR number entered by admin.
    """
    w = db.find_one('withdrawals', {'_id': wid})
    if not w:
        flash('Withdrawal not found.', 'danger')
        return redirect(url_for('admin_drivers.withdrawals_list'))
    if w.get('status') != 'pending':
        flash('Already processed.', 'info')
        return redirect(url_for('admin_drivers.withdrawals_list'))

    driver = db.find_one('drivers', {'_id': w['driver_id']})
    if not driver:
        flash('Driver not found.', 'danger')
        return redirect(url_for('admin_drivers.withdrawals_list'))

    amount = float(w.get('amount', 0))
    wallet = float(driver.get('wallet', 0))

    if amount > wallet + 0.01:
        flash(f'Insufficient wallet balance. Driver has ₹{wallet:.2f}, requested ₹{amount:.2f}.', 'danger')
        return redirect(url_for('admin_drivers.withdrawals_list'))

    # Settle any pending cash commission debts
    cash_debts = db.find('commissions', {
        'driver_id': driver['_id'], 'method': 'cash', 'status': 'pending'
    })
    cash_debt_total = round(sum(float(c.get('commission', COMMISSION)) for c in cash_debts), 2)
    for cc in cash_debts:
        db.update_one('commissions', {'_id': cc['_id']}, {'status': 'settled'})

    utr          = request.form.get('utr', '').strip()
    rzp_payout_id = ''

    # ── Try Razorpay X auto-payout ──────────────────────────────────────────
    if Config.RAZORPAY_X_ACCOUNT:
        from shared.payments import (create_razorpay_contact,
                                     create_fund_account_upi,
                                     create_fund_account_bank,
                                     trigger_payout)
        contact_id = driver.get('rzp_contact_id', '')
        if not contact_id:
            contact = create_razorpay_contact(driver)
            if contact and contact.get('id'):
                contact_id = contact['id']
                db.update_one('drivers', {'_id': driver['_id']}, {'rzp_contact_id': contact_id})

        fund_id = driver.get('rzp_fund_account_id', '')
        if contact_id and not fund_id:
            if w.get('payout_method') == 'upi' and w.get('upi_id'):
                fa = create_fund_account_upi(contact_id, w['upi_id'])
            else:
                fa = create_fund_account_bank(
                    contact_id, w.get('bank_account_no', ''),
                    w.get('bank_ifsc', ''), driver.get('name', '')
                )
            if fa and fa.get('id'):
                fund_id = fa['id']
                db.update_one('drivers', {'_id': driver['_id']}, {'rzp_fund_account_id': fund_id})

        if fund_id:
            mode = 'UPI' if w.get('payout_method') == 'upi' else 'IMPS'
            payout = trigger_payout(fund_id, amount, driver.get('name', ''), driver['_id'], mode)
            if payout and payout.get('id'):
                rzp_payout_id = payout['id']

    # ── Deduct wallet (net of cash debts already settled) ──────────────────
    new_wallet = round(max(0.0, wallet - amount), 2)
    db.update_one('drivers', {'_id': driver['_id']}, {'wallet': new_wallet})

    # ── Record withdrawal completion ────────────────────────────────────────
    note_parts = []
    if rzp_payout_id:
        note_parts.append(f'Razorpay payout: {rzp_payout_id}')
    if utr:
        note_parts.append(f'UTR: {utr}')
    if cash_debt_total:
        note_parts.append(f'₹{cash_debt_total:.0f} cash commission settled')

    db.update_one('withdrawals', {'_id': wid}, {
        'status':         'completed',
        'rzp_payout_id':  rzp_payout_id,
        'utr':            utr,
        'note':           ' | '.join(note_parts) or 'Processed by admin',
        'cash_debt_settled': cash_debt_total,
    })

    db.insert_one('payments', {
        'booking_id':          '',
        'razorpay_order_id':   '',
        'razorpay_payment_id': rzp_payout_id or utr or f'manual_{wid[:8]}',
        'amount':              amount,
        'currency':            'INR',
        'status':              'payout',
        'note':                f'Driver: {driver.get("name")} | {w.get("payout_method","?")} | UTR: {utr}',
    })

    if rzp_payout_id:
        flash(f'✅ ₹{amount:.2f} auto-transferred to {driver["name"]} via Razorpay X. ID: {rzp_payout_id}', 'success')
    else:
        flash(f'✅ ₹{amount:.2f} marked as paid to {driver["name"]}. UTR: {utr or "not provided"}', 'success')
    return redirect(url_for('admin_drivers.withdrawals_list'))

@admin_drivers_bp.route('/withdrawals/<wid>/reject', methods=['POST'])
@admin_required
def reject_withdrawal(wid):
    note = request.form.get('note', 'Rejected by admin').strip()
    w    = db.find_one('withdrawals', {'_id': wid})
    if w:
        db.update_one('withdrawals', {'_id': wid}, {'status': 'rejected', 'note': note})
    flash('Withdrawal rejected.', 'warning')
    return redirect(url_for('admin_drivers.withdrawals_list'))

@admin_drivers_bp.route('/withdrawals/api/stats')
@admin_required
def withdrawal_stats():
    all_w = db.find('withdrawals')
    return jsonify({
        'pending':   sum(1 for w in all_w if w.get('status') == 'pending'),
        'completed': sum(1 for w in all_w if w.get('status') == 'completed'),
        'total_paid': sum(float(w.get('amount', 0)) for w in all_w if w.get('status') == 'completed'),
    })

# ── Admin direct payout (from credentials page) ────────────────────────────────
@admin_drivers_bp.route('/api/admin-payout', methods=['POST'])
@admin_required
def admin_direct_payout():
    """Admin initiates direct payout to a driver from the credentials page."""
    data      = request.get_json() or {}
    driver_id = data.get('driver_id', '')
    amount    = float(data.get('amount', 0) or 0)
    utr       = data.get('utr', '').strip()

    driver = db.find_one('drivers', {'_id': driver_id})
    if not driver:
        return jsonify({'success': False, 'error': 'Driver not found'}), 404

    wallet = float(driver.get('wallet', 0) or 0)
    if amount < 100:
        return jsonify({'success': False, 'error': 'Minimum payout is ₹100'}), 400
    if amount > wallet + 0.01:
        return jsonify({'success': False,
                        'error': f'Driver wallet ₹{wallet:.2f} — insufficient for ₹{amount:.2f}'}), 400

    if not (driver.get('upi_id') or driver.get('bank_account_no')):
        return jsonify({'success': False, 'error': 'Driver has no payment credentials saved'}), 400

    # Settle cash debts
    cash_debts = db.find('commissions', {
        'driver_id': driver_id, 'method': 'cash', 'status': 'pending'
    })
    cash_debt_total = round(sum(float(c.get('commission', COMMISSION)) for c in cash_debts), 2)
    for cc in cash_debts:
        db.update_one('commissions', {'_id': cc['_id']}, {'status': 'settled'})

    rzp_payout_id = ''

    # Try Razorpay X auto-payout
    if Config.RAZORPAY_X_ACCOUNT:
        from shared.payments import (create_razorpay_contact, create_fund_account_upi,
                                     create_fund_account_bank, trigger_payout)
        contact_id = driver.get('rzp_contact_id', '')
        if not contact_id:
            contact = create_razorpay_contact(driver)
            if contact and contact.get('id'):
                contact_id = contact['id']
                db.update_one('drivers', {'_id': driver_id}, {'rzp_contact_id': contact_id})

        fund_id = driver.get('rzp_fund_account_id', '')
        if contact_id and not fund_id:
            if driver.get('payout_method') == 'upi' and driver.get('upi_id'):
                fa = create_fund_account_upi(contact_id, driver['upi_id'])
            else:
                fa = create_fund_account_bank(contact_id, driver.get('bank_account_no',''),
                                              driver.get('bank_ifsc',''), driver.get('name',''))
            if fa and fa.get('id'):
                fund_id = fa['id']
                db.update_one('drivers', {'_id': driver_id}, {'rzp_fund_account_id': fund_id})

        if fund_id:
            mode   = 'UPI' if driver.get('payout_method') == 'upi' else 'IMPS'
            payout = trigger_payout(fund_id, amount, driver.get('name',''), driver_id, mode)
            if payout and payout.get('id'):
                rzp_payout_id = payout['id']

    # Deduct wallet
    db.update_one('drivers', {'_id': driver_id}, {
        'wallet': round(max(0.0, wallet - amount), 2)
    })

    # Record withdrawal
    db.insert_one('withdrawals', {
        'driver_id':         driver_id,
        'driver_name':       driver.get('name', ''),
        'driver_email':      driver.get('email', ''),
        'amount':            amount,
        'payout_method':     driver.get('payout_method', ''),
        'upi_id':            driver.get('upi_id', ''),
        'bank_account_no':   driver.get('bank_account_no', ''),
        'bank_ifsc':         driver.get('bank_ifsc', ''),
        'status':            'completed',
        'rzp_payout_id':     rzp_payout_id,
        'utr':               utr,
        'cash_debt_settled': cash_debt_total,
        'note':              (f'Admin direct payout | UTR: {utr}'
                              if utr else 'Admin direct payout')
                              + (f' | Razorpay: {rzp_payout_id}' if rzp_payout_id else ''),
    })

    db.insert_one('payments', {
        'booking_id': '', 'razorpay_order_id': '',
        'razorpay_payment_id': rzp_payout_id or utr or f'admin_{driver_id[:8]}',
        'amount': amount, 'currency': 'INR', 'status': 'payout',
        'note': f'Driver payout: {driver.get("name")} ₹{amount}',
    })

    if rzp_payout_id:
        msg = f'₹{amount:.2f} auto-transferred via Razorpay X. ID: {rzp_payout_id}'
    else:
        msg = f'₹{amount:.2f} marked as paid. UTR: {utr or "not provided"}. Transfer manually via UPI if not done.'

    return jsonify({'success': True, 'message': msg})
