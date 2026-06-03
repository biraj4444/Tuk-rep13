import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from flask import (Blueprint, render_template, request,
                   redirect, url_for, flash, jsonify, session)
from functools import wraps
from shared import db
from shared.config import Config

driver_rides_bp = Blueprint('driver_rides', __name__)

COMMISSION = Config.PLATFORM_COMMISSION  # ₹2 flat per ride

def driver_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get('role') != 'driver' or not session.get('user_id'):
            return redirect(url_for('driver_auth.login'))
        return f(*args, **kwargs)
    return decorated

def get_driver():
    uid = session.get('user_id', '')
    if not uid: return None
    return db.find_one('drivers', {'_id': uid})

@driver_rides_bp.route('/')
@driver_required
def my_rides():
    driver = get_driver()
    if not driver:
        session.clear()
        flash('Session expired. Please log in again.', 'warning')
        return redirect(url_for('driver_auth.login'))
    bookings = db.find('bookings', {'driver_id': driver['_id']})
    bookings.sort(key=lambda b: b.get('created_at', ''), reverse=True)
    return render_template('driver/my_rides.html', driver=driver,
                           bookings=bookings, commission=COMMISSION)

@driver_rides_bp.route('/<booking_id>')
@driver_required
def ride_detail(booking_id):
    driver = get_driver()
    if not driver:
        session.clear()
        return redirect(url_for('driver_auth.login'))
    booking = db.find_one('bookings', {'_id': booking_id})
    if not booking:
        flash('Ride not found.', 'danger')
        return redirect(url_for('driver_rides.my_rides'))
    customer = db.find_one('users', {'_id': booking.get('customer_id', '')}) \
               if booking.get('customer_id') else None
    # Calculate what driver earns
    fare        = float(booking.get('fare', 0) or 0)
    # Use stored driver_earn if present, else compute from current commission
    driver_earn = float(booking.get('driver_earn') or max(0.0, round(fare - COMMISSION, 2)))
    return render_template('driver/ride_detail.html',
                           driver=driver, booking=booking,
                           customer=customer,
                           commission=COMMISSION,
                           driver_earn=driver_earn)

@driver_rides_bp.route('/<booking_id>/status', methods=['POST'])
@driver_required
def update_status(booking_id):
    driver = get_driver()
    if not driver:
        return jsonify({'success': False, 'error': 'Session expired'}), 401
    booking = db.find_one('bookings', {'_id': booking_id})
    if not booking or booking.get('driver_id') != driver['_id']:
        return jsonify({'success': False, 'error': 'Not authorized'}), 403

    data       = request.get_json() or {}
    new_status = data.get('status', '')
    if new_status not in ('in_progress', 'completed'):
        return jsonify({'success': False, 'error': 'Invalid status'}), 400

    db.update_one('bookings', {'_id': booking_id}, {'status': new_status})

    if new_status == 'completed':
        fare         = float(booking.get('fare', 0) or 0)
        pay_method   = booking.get('payment_method', 'online')
        driver_earn  = max(0.0, round(fare - COMMISSION, 2))

        # Commission record
        commission_note = (
            f"₹{COMMISSION:.0f} platform commission deducted from ₹{fare:.0f} fare."
        )
        if pay_method == 'cash':
            # CASH: driver already has the money. Do NOT add to wallet.
            # Record commission as a debt to settle on next online payment.
            db.insert_one('commissions', {
                'booking_id':  booking_id,
                'driver_id':   driver['_id'],
                'driver_name': driver.get('name', ''),
                'fare':        fare,
                'commission':  COMMISSION,
                'method':      'cash',
                'status':      'pending',
                'note':        'Cash ride — driver owes commission',
            })
            db.update_one('drivers', {'_id': driver['_id']}, {
                'total_rides':    (driver.get('total_rides', 0) or 0) + 1,
                'total_earnings': round((driver.get('total_earnings', 0.0) or 0.0) + fare, 2),
            })
            wallet_msg = (
                'Cash ride ₹' + str(int(fare)) + ' done! You already have the cash. '
                'Your ₹' + str(int(COMMISSION)) + ' platform fee will be deducted from your next online payout.'
            )
        else:
            # ONLINE: settle any pending cash commissions first
            pending_cash = db.find('commissions', {
                'driver_id': driver['_id'],
                'method':    'cash',
                'status':    'pending',
            })
            cash_debt = round(sum(float(cc.get('commission', COMMISSION)) for cc in pending_cash), 2)
            net_earn  = max(0.0, round(driver_earn - cash_debt, 2))

            for cc in pending_cash:
                db.update_one('commissions', {'_id': cc['_id']}, {'status': 'settled'})

            db.insert_one('commissions', {
                'booking_id':          booking_id,
                'driver_id':           driver['_id'],
                'driver_name':         driver.get('name', ''),
                'fare':                fare,
                'commission':          COMMISSION,
                'cash_debt_deducted':  cash_debt,
                'method':              'online',
                'status':              'deducted',
                'note':                (
                    'Online ₹' + str(int(fare)) + ' — ₹' + str(int(COMMISSION)) + ' fee'
                    + (' + ₹' + str(int(cash_debt)) + ' cash debt' if cash_debt > 0 else '')
                ),
            })
            db.update_one('drivers', {'_id': driver['_id']}, {
                'total_rides':    (driver.get('total_rides', 0) or 0) + 1,
                'total_earnings': round((driver.get('total_earnings', 0.0) or 0.0) + driver_earn, 2),
                'wallet':         round((driver.get('wallet', 0.0) or 0.0) + net_earn, 2),
            })
            driver_earn = net_earn
            if cash_debt > 0:
                wallet_msg = (
                    'Ride complete! ₹' + str(int(net_earn)) + ' added to wallet '
                    '(₹' + str(int(fare)) + ' − ₹' + str(int(COMMISSION)) + ' fee − '
                    '₹' + str(int(cash_debt)) + ' cash debt = ₹' + str(int(net_earn)) + ')'
                )
            else:
                wallet_msg = (
                    'Ride complete! ₹' + str(int(driver_earn)) + ' added to wallet '
                    '(₹' + str(int(COMMISSION)) + ' fee deducted)'
                )

        return jsonify({
            'success':     True,
            'status':      new_status,
            'driver_earn': driver_earn,
            'commission':  COMMISSION,
            'fare':        fare,
            'pay_method':  pay_method,
            'message':     wallet_msg,
        })

    return jsonify({'success': True, 'status': new_status})

# ── Cash payment confirmed by driver ─────────────────────────────────────────
@driver_rides_bp.route('/<booking_id>/cash-received', methods=['POST'])
@driver_required
def cash_received(booking_id):
    """Driver confirms cash was received from customer."""
    driver = get_driver()
    if not driver:
        return jsonify({'success': False, 'error': 'Session expired'}), 401
    booking = db.find_one('bookings', {'_id': booking_id})
    if not booking or booking.get('driver_id') != driver['_id']:
        return jsonify({'success': False, 'error': 'Not authorized'}), 403
    if booking.get('payment_method') != 'cash':
        return jsonify({'success': False, 'error': 'This is not a cash booking'}), 400

    db.update_one('bookings', {'_id': booking_id}, {
        'payment_status': 'paid_cash',
        'cash_confirmed': True,
    })
    return jsonify({'success': True, 'message': 'Cash payment confirmed.'})

@driver_rides_bp.route('/api/active')
@driver_required
def active_ride_api():
    driver = get_driver()
    if not driver: return jsonify({'active': None})
    booking = db.find_one('bookings', {'driver_id': driver['_id'], 'status': 'in_progress'})
    if not booking: return jsonify({'active': None})
    customer = db.find_one('users', {'_id': booking.get('customer_id', '')}) \
               if booking.get('customer_id') else None
    fare = float(booking.get('fare', 0) or 0)
    return jsonify({'active': {
        '_id':        booking['_id'],
        'pickup':     booking.get('pickup_address', ''),
        'dropoff':    booking.get('dropoff_address', ''),
        'fare':       fare,
        'driver_earn':max(0.0, round(fare - COMMISSION, 2)),
        'commission': COMMISSION,
        'pay_method': booking.get('payment_method', 'online'),
        'hours':      booking.get('hours', 1),
        'customer':   customer.get('name', '') if customer else '',
        'phone':      customer.get('phone', '') if customer else '',
    }})

@driver_rides_bp.route('/api/booking-locations/<booking_id>')
@driver_required
def booking_locations_api(booking_id):
    driver  = get_driver()
    if not driver: return jsonify({'error': 'Session expired'}), 401
    booking = db.find_one('bookings', {'_id': booking_id})
    if not booking or booking.get('driver_id') != driver['_id']:
        return jsonify({'error': 'Not authorized'}), 403
    fare = float(booking.get('fare', 0) or 0)
    return jsonify({
        'pickup':     {'lat': booking.get('pickup_lat',0), 'lng': booking.get('pickup_lng',0), 'address': booking.get('pickup_address','')},
        'dropoff':    {'lat': booking.get('dropoff_lat',0), 'lng': booking.get('dropoff_lng',0), 'address': booking.get('dropoff_address','')},
        'distance_km':booking.get('distance_km', 0),
        'fare':       fare,
        'driver_earn':max(0.0, round(fare - COMMISSION, 2)),
        'commission': COMMISSION,
        'pay_method': booking.get('payment_method', 'online'),
        'customer':   booking.get('customer_name', ''),
        'status':     booking.get('status', ''),
    })
