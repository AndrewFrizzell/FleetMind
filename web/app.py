import os
import sys
# Add project root (fleetmind/) to Python path
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
sys.path.append(os.path.dirname(__file__))

from flask import Flask

from routes.auth_helpers import can_inspect, has_permission
from routes.auth_routes import (
    auth_bp
)

from routes.dashboard_routes import (
    dashboard_bp
)

from routes.machine_routes import (
    machine_bp
)

from routes.inspection_routes import (
    inspection_bp
)

from routes.job_routes import (
    job_bp
)

from routes.work_order_routes import (
    work_order_bp
)

from routes.part_routes import (
    part_bp
)

from routes.maintenance_routes import(
    maintenance_bp
)

from routes.company_admin import(
    company_admin_bp
)




app = Flask(__name__)
app.jinja_env.globals.update(has_permission=has_permission, can_inspect=can_inspect)
app.secret_key = os.environ.get("FLEETMIND_SECRET_KEY") or os.urandom(32)

app.register_blueprint(auth_bp)
app.register_blueprint(dashboard_bp)
app.register_blueprint(machine_bp)
app.register_blueprint(inspection_bp)
app.register_blueprint(job_bp)
app.register_blueprint(work_order_bp)
app.register_blueprint(part_bp)
app.register_blueprint(maintenance_bp)
app.register_blueprint(company_admin_bp)


if __name__ == "__main__":
    #run from /web with python app.py
    app.run(debug=True)