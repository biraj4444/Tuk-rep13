"""
payments.py — Razorpay integration.

ERROR YOU SAW: "Authentication failed"
CAUSE: Old test keys (rzp_test_...) in .env — now fixed with live keys.

IMPORTANT: Razorpay live mode requires your website domain to be added in
Razorpay Dashboard → Settings → Website/App → Add domain.
For local Termux testing: add http://localhost:5001 OR use ngrok.

Razorpay X (auto driver payouts): leave RAZORPAY_X_ACCOUNT blank until
you activate Razorpay X in dashboard. Manual payouts work without it.
"""
import hmac, hashlib, requests
from shared.config import Config
from shared import db


def _get_client():
    """Get Razorpay client with current config keys (loaded fresh each time)."""
    import razorpay
    return razorpay.Client(auth=(Config.RAZORPAY_KEY_ID, Config.RAZORPAY_KEY_SECRET))


def create_order(amount_inr: float, booking_id: str, notes: dict = None) -> dict:
    """
    Create Razorpay order. amount_inr in rupees → converts to paise.

    Requires live keys in .env: RAZORPAY_KEY_ID=rzp_live_...
    Minimum amount: ₹1 (100 paise).
    """
    if amount_inr < 1:
        raise ValueError(f"Amount too small: ₹{amount_inr}. Minimum ₹1.")

    client = _get_client()
    order = client.order.create({
        "amount":   int(round(amount_inr * 100)),   # paise
        "currency": "INR",
        "receipt":  str(booking_id)[:40],            # max 40 chars
        "notes":    notes or {},
        "payment_capture": 1,                        # auto-capture payment
    })
    return order


def verify_payment(razorpay_order_id: str,
                   razorpay_payment_id: str,
                   razorpay_signature: str) -> bool:
    """
    Verify Razorpay payment signature.
    Called after customer completes payment on Razorpay checkout.
    Returns True if signature is valid (payment genuine).
    """
    if not all([razorpay_order_id, razorpay_payment_id, razorpay_signature]):
        return False
    try:
        msg      = f"{razorpay_order_id}|{razorpay_payment_id}"
        expected = hmac.new(
            Config.RAZORPAY_KEY_SECRET.encode('utf-8'),
            msg.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, razorpay_signature)
    except Exception as e:
        print(f"[Razorpay] verify_payment error: {e}")
        return False


def record_payment(booking_id: str,
                   razorpay_order_id: str,
                   razorpay_payment_id: str,
                   amount: float,
                   status: str = "captured") -> dict:
    """Record payment to DB."""
    return db.insert_one("payments", {
        "booking_id":          booking_id,
        "razorpay_order_id":   razorpay_order_id,
        "razorpay_payment_id": razorpay_payment_id,
        "amount":              round(amount, 2),
        "currency":            "INR",
        "status":              status,
    })


# ── Razorpay X Payouts (driver withdrawals — optional) ───────────────────────
# Activate Razorpay X at razorpay.com/dashboard → Razorpay X → Get Started
# Then add your X account number to .env as RAZORPAY_X_ACCOUNT=

RZP_X_BASE = "https://api.razorpay.com/v1"


def _rzp_auth():
    return (Config.RAZORPAY_KEY_ID, Config.RAZORPAY_KEY_SECRET)


def create_razorpay_contact(driver: dict) -> dict | None:
    """Create Razorpay Contact for a driver (needed before payout)."""
    try:
        resp = requests.post(
            f"{RZP_X_BASE}/contacts",
            json={
                "name":         driver.get('name', ''),
                "email":        driver.get('email', ''),
                "contact":      driver.get('phone', ''),
                "type":         "vendor",
                "reference_id": driver['_id'][:16],
            },
            auth=_rzp_auth(),
            timeout=15
        )
        data = resp.json()
        return data if data.get('id') else None
    except Exception as e:
        print(f"[Razorpay] contact error: {e}")
        return None


def create_fund_account_upi(contact_id: str, upi_id: str) -> dict | None:
    """Create UPI fund account for a driver contact."""
    try:
        resp = requests.post(
            f"{RZP_X_BASE}/fund_accounts",
            json={
                "contact_id":   contact_id,
                "account_type": "vpa",
                "vpa":          {"address": upi_id},
            },
            auth=_rzp_auth(),
            timeout=15
        )
        data = resp.json()
        return data if data.get('id') else None
    except Exception as e:
        print(f"[Razorpay] fund_account_upi error: {e}")
        return None


def create_fund_account_bank(contact_id: str, account_no: str,
                              ifsc: str, account_name: str) -> dict | None:
    """Create bank fund account for a driver contact."""
    try:
        resp = requests.post(
            f"{RZP_X_BASE}/fund_accounts",
            json={
                "contact_id":   contact_id,
                "account_type": "bank_account",
                "bank_account": {
                    "name":           account_name,
                    "ifsc":           ifsc.upper(),
                    "account_number": account_no,
                },
            },
            auth=_rzp_auth(),
            timeout=15
        )
        data = resp.json()
        return data if data.get('id') else None
    except Exception as e:
        print(f"[Razorpay] fund_account_bank error: {e}")
        return None


def trigger_payout(fund_account_id: str, amount_inr: float,
                   driver_name: str, driver_id: str,
                   mode: str = "UPI") -> dict | None:
    """
    Trigger automatic payout via Razorpay X.
    mode = 'UPI' (instant) or 'IMPS' (bank, 24x7) or 'NEFT' (bank, business hours)
    Requires RAZORPAY_X_ACCOUNT in .env and sufficient Razorpay X balance.
    """
    if not Config.RAZORPAY_X_ACCOUNT:
        print("[Razorpay] RAZORPAY_X_ACCOUNT not set — skipping auto-payout")
        return None
    try:
        resp = requests.post(
            f"{RZP_X_BASE}/payouts",
            json={
                "account_number":       Config.RAZORPAY_X_ACCOUNT,
                "fund_account_id":      fund_account_id,
                "amount":               int(amount_inr * 100),
                "currency":             "INR",
                "mode":                 mode,
                "purpose":              "payout",
                "queue_if_low_balance": True,
                "reference_id":         f"drv_{driver_id[:8]}_{int(amount_inr)}",
                "narration":            f"E-TukTukGo earnings - {driver_name}",
            },
            auth=_rzp_auth(),
            timeout=20
        )
        data = resp.json()
        return data if data.get('id') else None
    except Exception as e:
        print(f"[Razorpay] payout error: {e}")
        return None
