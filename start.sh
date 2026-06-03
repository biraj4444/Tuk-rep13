#!/data/data/com.termux/files/usr/bin/bash
# ════════════════════════════════════════════
#  E-TukTukGo v2 — Termux Launcher
# ════════════════════════════════════════════
clear
echo ""
echo "🛺  E-TukTukGo — Electric Ride Platform"
echo "════════════════════════════════════════"
echo ""

# Go to project directory
cd "$(dirname "$0")"

# Install Python dependencies
echo "📦 Checking dependencies..."
pip install flask python-dotenv requests razorpay pymongo dnspython \
    --break-system-packages -q 2>/dev/null

# First-run database seed
if [ ! -f "db.json" ]; then
    echo "🌱 First run — seeding database..."
    python seed_db.py
    echo ""
fi

echo ""
echo "  Choose portal to start:"
echo "  ─────────────────────────────────────"
echo "  1) Customer Portal  → http://127.0.0.1:5001"
echo "  2) Driver Portal    → http://127.0.0.1:5002"
echo "  3) Admin Portal     → http://127.0.0.1:5003"
echo "  4) All 3 Portals    (recommended)"
echo "  5) Seed / Reset DB"
echo "  ─────────────────────────────────────"
echo ""
read -rp "  Enter choice [1-5]: " choice

case $choice in
  1)
    echo "Starting Customer Portal..."
    python customer_portal/app.py ;;
  2)
    echo "Starting Driver Portal..."
    python driver_portal/app.py ;;
  3)
    echo "Starting Admin Portal..."
    python admin_portal/app.py ;;
  4)
    echo "Starting all 3 portals..."
    python run_all.py ;;
  5)
    echo "Seeding database..."
    python seed_db.py
    echo "Done! Run start.sh again to start portals." ;;
  *)
    echo "Invalid choice. Please run start.sh again."
    exit 1 ;;
esac
