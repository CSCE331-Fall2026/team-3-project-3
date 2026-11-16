"""Kitchen staff JSON API: sign in, read the order queue, and change order status.

POST requests need the session CSRF token in the X-CSRF-Token header (see src/app.py);
GET /kitchen/api/session returns it.
"""

import hmac
from functools import wraps

import psycopg
from flask import Blueprint, current_app, jsonify, request, session

from . import db

bp = Blueprint("kitchen", __name__, url_prefix="/kitchen/api")


@bp.errorhandler(psycopg.Error)
@bp.errorhandler(RuntimeError)
def database_error(error):
    """Return a safe message when the database is unavailable or misconfigured."""
    current_app.logger.error("Kitchen database operation failed: %s", type(error).__name__)
    return jsonify(error="The kitchen queue is unavailable. Please try again shortly."), 503


@bp.errorhandler(db.KitchenError)
def invalid_change(error):
    """Reject a status change that is not allowed."""
    return jsonify(error=str(error)), 409


@bp.errorhandler(db.OrderNotTracked)
def not_tracked(_error):
    """Report an order that does not exist or predates kitchen tracking."""
    return jsonify(error="That order is not in the kitchen queue."), 404


def kitchen_required(view):
    """Allow signed-in kitchen staff and managers; return 401 JSON otherwise."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        """Check kitchen or manager authorization before running the view."""
        if not (session.get("kitchen") or session.get("manager")):
            return jsonify(error="Sign in with the kitchen PIN."), 401
        return view(*args, **kwargs)

    return wrapped


@bp.get("/session")
def kitchen_session():
    """Report whether this browser is signed in to the kitchen, plus the CSRF token."""
    return jsonify(
        signed_in=bool(session.get("kitchen") or session.get("manager")),
        csrf=session["csrf"],
    )


@bp.post("/login")
def login():
    """Sign in to the kitchen with the configured kitchen PIN."""
    pin = current_app.config.get("KITCHEN_PIN")
    if not pin:
        return jsonify(error="The kitchen PIN is not configured."), 503
    body = request.get_json(silent=True) or {}
    supplied = body.get("pin")
    if not isinstance(supplied, str) or not hmac.compare_digest(supplied, pin):
        return jsonify(error="Incorrect PIN."), 401
    session["kitchen"] = True
    return jsonify(signed_in=True)


@bp.post("/logout")
def logout():
    """Sign out of the kitchen; a manager session is left as it was."""
    session.pop("kitchen", None)
    return jsonify(signed_in=bool(session.get("manager")))


@bp.get("/statuses")
@kitchen_required
def statuses():
    """List every order status in display order."""
    return jsonify(statuses=db.statuses())


@bp.get("/orders")
@kitchen_required
def active_orders():
    """List pending and working orders, oldest first; ?status= filters to one."""
    return jsonify(orders=db.active_orders(request.args.get("status") or None))


@bp.get("/orders/finished")
@kitchen_required
def finished_orders():
    """List orders finished in the last ?minutes= (default 15, max 240)."""
    minutes = request.args.get("minutes", 15, type=int)
    if minutes is None or not 1 <= minutes <= 240:
        return jsonify(error="Minutes must be between 1 and 240."), 400
    return jsonify(orders=db.recent_finished(minutes))


@bp.get("/orders/<int:order_id>")
@kitchen_required
def one_order(order_id):
    """Return one tracked order."""
    return jsonify(db.order(order_id))


@bp.post("/orders/<int:order_id>/status")
@kitchen_required
def change_status(order_id):
    """Move an order to the status in the JSON body, e.g. {"status": "working"}."""
    body = request.get_json(silent=True) or {}
    status = body.get("status")
    if not isinstance(status, str):
        return jsonify(error='Send JSON like {"status": "working"}.'), 400
    return jsonify(db.set_status(order_id, status))
