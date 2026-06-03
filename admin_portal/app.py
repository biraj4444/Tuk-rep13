"""
Super Admin Portal — Port 5003
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from flask import Flask
from shared.config import Config
from admin_portal.routes.auth      import admin_auth_bp
from admin_portal.routes.dashboard import admin_dash_bp
from admin_portal.routes.users     import admin_users_bp
from admin_portal.routes.drivers   import admin_drivers_bp
from admin_portal.routes.bookings  import admin_bookings_bp
from admin_portal.routes.pricing   import admin_pricing_bp
from admin_portal.routes.payments  import admin_payments_bp
from admin_portal.routes.settings  import admin_settings_bp
from shared import db

def create_app():
    app = Flask(__name__,
                template_folder='templates',
                static_folder='static')
    app.config.from_object(Config)
    app.config['SESSION_COOKIE_NAME'] = 'etuktuk_admin'

    app.register_blueprint(admin_auth_bp)
    app.register_blueprint(admin_dash_bp,     url_prefix='/dashboard')
    app.register_blueprint(admin_users_bp,    url_prefix='/users')
    app.register_blueprint(admin_drivers_bp,  url_prefix='/drivers')
    app.register_blueprint(admin_bookings_bp, url_prefix='/bookings')
    app.register_blueprint(admin_pricing_bp,  url_prefix='/pricing')
    app.register_blueprint(admin_payments_bp, url_prefix='/payments')
    app.register_blueprint(admin_settings_bp, url_prefix='/settings')

    # ── Global context: pending_count available on every admin page ──────────
    @app.context_processor
    def inject_pending_count():
        return {
            'pending_count':    db.count('drivers', {'approval': 'pending'}),
            'withdrawal_count': db.count('withdrawals', {'status': 'pending'}),
        }

    return app

app = create_app()


# ── One-time seed endpoint (Render first run) ─────────────────────────────────
@app.route('/api/seed')
def api_seed():
    from shared import db
    from shared.auth import hash_password
    from flask import jsonify
    results = []
    # Seed admin
    if not db.find_one('admins', {'email': 'admin@etuktuk.in'}):
        db.insert_one('admins', {
            'name': 'Admin', 'email': 'admin@etuktuk.in',
            'password_hash': hash_password('Admin@1234'), 'role': 'admin',
        })
        results.append('admin created')
    # Seed driver
    if not db.find_one('drivers', {'email': 'driver1@etuktuk.in'}):
        db.insert_one('drivers', {
            'name': 'Raju Sharma', 'email': 'driver1@etuktuk.in',
            'phone': '9876543210', 'vehicle_number': 'AS01EV1234',
            'license_no': 'AS0120240001',
            'password_hash': hash_password('Driver@1234'),
            'approval': 'approved', 'status': 'online',
            'wallet': 0.0, 'rating': 5.0, 'total_rides': 0,
            'total_earnings': 0.0, 'lat': 26.7509, 'lng': 94.2037,
        })
        results.append('driver created')
    # Seed customer
    if not db.find_one('users', {'email': 'customer1@etuktuk.in'}):
        db.insert_one('users', {
            'name': 'Test Customer', 'email': 'customer1@etuktuk.in',
            'phone': '9876543211',
            'password_hash': hash_password('Customer@1234'),
            'role': 'customer', 'loyalty_points': 0, 'wallet': 0.0,
        })
        results.append('customer created')
    # Seed zone
    if not db.find_one('zones', {'name': 'Jorhat'}):
        db.insert_one('zones', {
            'name': 'Jorhat', 'center_lat': 26.7509, 'center_lng': 94.2037,
            'radius_km': 15, 'base_fare': 30, 'price_per_km': 8,
            'price_per_hour': 50, 'minimum_fare': 50, 'interzone_surcharge': 20,
        })
        results.append('zone created')
    if not results:
        return jsonify({'message': 'Already seeded', 'done': []})
    return jsonify({'message': 'Seeded successfully', 'done': results})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5003, debug=True)
