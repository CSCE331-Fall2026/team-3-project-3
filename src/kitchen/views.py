"""Kitchen staff JSON API: sign in, read the order queue, and change order status.

POST requests need the session CSRF token in the X-CSRF-Token header (see src/app.py);
GET /kitchen/api/session returns it.
"""

import hmac
from functools import wraps

import psycopg
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..staff.db import restock_report
from . import db

bp = Blueprint("kitchen", __name__, url_prefix="/kitchen/api")
pages = Blueprint("kitchen_pages", __name__, template_folder="templates")
BOARD_ACTIONS = {"start": ("pending", "working"), "complete": ("working", "finished")}


@pages.errorhandler(psycopg.Error)
@pages.errorhandler(RuntimeError)
def board_database_error(error):
    """Render an accessible error page when a kitchen page cannot load.

    Handles database and runtime failures raised by the kitchen HTML pages.
    The exception type is logged but not exposed; staff see a generic message
    naming either the board or the restock report depending on the endpoint.

    Args:
        error: The ``psycopg.Error`` or ``RuntimeError`` that interrupted the
            page request.

    Returns:
        tuple: A rendered ``staff/error.html`` response with status 503.
    """
    current_app.logger.error(
        "Kitchen database operation failed: %s", type(error).__name__
    )
    is_restock = request.endpoint == "kitchen_pages.restock"
    return render_template(
        "staff/error.html",
        title="Restock report unavailable" if is_restock else "Kitchen board unavailable",
        message=(
            "The restock report is unavailable. Please try again shortly."
            if is_restock
            else "The kitchen queue is unavailable. Please try again shortly."
        ),
    ), 503


@pages.route("/kitchen/login", methods=["GET", "POST"])
def board_login():
    """Open a kitchen session using the configured kitchen PIN.

    GET renders the login form. POST compares the submitted ``pin`` form field
    against the configured kitchen PIN in constant time.

    Side effects:
        On success sets ``session["kitchen"]`` and redirects (303) to the
        kitchen board. On failure flashes an error message and re-renders the
        form.

    Returns:
        str | werkzeug.Response: The rendered login template, or a redirect to
        the board after a successful sign-in.
    """
    if request.method == "POST":
        pin = current_app.config["KITCHEN_PIN"]
        if pin and hmac.compare_digest(
            request.form.get("pin", "").encode(), pin.encode()
        ):
            session["kitchen"] = True
            return redirect(url_for(".board"), code=303)
        flash(
            "Incorrect PIN." if pin else "The kitchen PIN is not configured.", "error"
        )
    return render_template("kitchen/login.html")


@pages.post("/kitchen/logout")
def board_logout():
    """Clear the kitchen session and return to the Staff menu.

    Side effects:
        Removes the ``kitchen`` key from the session; a manager session is
        left untouched.

    Returns:
        werkzeug.Response: A 303 redirect to the staff mode-select page.
    """
    session.pop("kitchen", None)
    return redirect(url_for("staff.mode_select"), code=303)


@pages.get("/kitchen")
def board():
    """Display the restaurant's orders for the current day.

    Requires a kitchen session; browsers without one are redirected to the
    login page. The ``view=completed`` query parameter switches the board to
    today's finished orders; otherwise pending and working orders are shown
    with the action buttons for advancing them.

    Returns:
        str | werkzeug.Response: The rendered ``kitchen/board.html`` template,
        or a redirect to the login page when not signed in.
    """
    if not session.get("kitchen"):
        return redirect(url_for(".board_login"))
    completed = request.args.get("view") == "completed"
    orders = db.today_orders(completed)
    columns = (
        [("finished", "Completed", None, None)]
        if completed
        else [
            ("pending", "Ordered", "start", "Start order"),
            ("working", "In progress", "complete", "Mark completed"),
        ]
    )
    return render_template(
        "kitchen/board.html", orders=orders, columns=columns, completed=completed
    )


@pages.get("/kitchen/restock")
def restock():
    """Display active inventory at or below its minimum threshold.

    Requires a kitchen session; browsers without one are redirected to the
    login page. The report rows come from the staff restock report.

    Returns:
        str | werkzeug.Response: The rendered ``kitchen/restock.html``
        template, or a redirect to the login page when not signed in.
    """
    if not session.get("kitchen"):
        return redirect(url_for(".board_login"))
    return render_template("kitchen/restock.html", rows=restock_report())


@pages.post("/kitchen/orders/<int:order_id>/<action>")
def board_action(order_id, action):
    """Advance a current-day order from its expected board column.

    Requires a kitchen session. The ``action`` must name a board button from
    ``BOARD_ACTIONS`` ("start" or "complete"); the expected current status is
    enforced so a stale board cannot double-apply an action.

    Side effects:
        Updates the order's kitchen status (see ``db.set_status``) and flashes
        an error message when the order is no longer on today's board or the
        transition is rejected.

    Args:
        order_id (int): The order to act on, from the URL.
        action (str): The board action name, from the URL.

    Returns:
        werkzeug.Response | tuple: A 303 redirect to the board (or to the
        login page when not signed in), or a rendered error page with status
        404 for an unknown action.
    """
    if not session.get("kitchen"):
        return redirect(url_for(".board_login"), code=303)
    if action not in BOARD_ACTIONS:
        return render_template(
            "staff/error.html",
            title="Unknown action",
            message="Choose an action from the kitchen board.",
        ), 404
    previous, target = BOARD_ACTIONS[action]
    try:
        db.set_status(order_id, target, expected_today_status=previous)
    except db.OrderNotTracked:
        flash("That order is no longer on today's board.", "error")
    except db.KitchenError as error:
        flash(str(error), "error")
    return redirect(url_for(".board"), code=303)


@bp.errorhandler(psycopg.Error)
@bp.errorhandler(RuntimeError)
def database_error(error):
    """Return a safe message when the database is unavailable or misconfigured.

    Handles database and runtime failures raised by the kitchen JSON API. The
    exception type is logged but not exposed to the client.

    Args:
        error: The ``psycopg.Error`` or ``RuntimeError`` that interrupted the
            API request.

    Returns:
        tuple: A JSON body ``{"error": ...}`` with status 503.
    """
    current_app.logger.error(
        "Kitchen database operation failed: %s", type(error).__name__
    )
    return jsonify(
        error="The kitchen queue is unavailable. Please try again shortly."
    ), 503


@bp.errorhandler(db.KitchenError)
def invalid_change(error):
    """Reject a status change that is not allowed.

    Args:
        error (db.KitchenError): The rejected-change exception; its message is
            staff-safe and returned to the client.

    Returns:
        tuple: A JSON body ``{"error": ...}`` with status 409.
    """
    return jsonify(error=str(error)), 409


@bp.errorhandler(db.OrderNotTracked)
def not_tracked(_error):
    """Report an order that does not exist or predates kitchen tracking.

    Args:
        _error (db.OrderNotTracked): The lookup failure; unused because the
            response message is fixed.

    Returns:
        tuple: A JSON body ``{"error": ...}`` with status 404.
    """
    return jsonify(error="That order is not in the kitchen queue."), 404


def kitchen_required(view):
    """Allow signed-in kitchen staff and managers; return 401 JSON otherwise.

    Args:
        view: The Flask view function to protect.

    Returns:
        The wrapped view, which answers with a JSON ``{"error": ...}`` body
        and status 401 when neither ``session["kitchen"]`` nor
        ``session["manager"]`` is set, and otherwise calls the original view.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        """Check kitchen or manager authorization before running the view.

        Args:
            *args: Positional arguments forwarded to the wrapped view.
            **kwargs: Keyword arguments forwarded to the wrapped view.

        Returns:
            The wrapped view's response, or a JSON 401 error when the session
            carries no kitchen or manager sign-in.
        """
        if not (session.get("kitchen") or session.get("manager")):
            return jsonify(error="Sign in with the kitchen PIN."), 401
        return view(*args, **kwargs)

    return wrapped


@bp.get("/session")
def kitchen_session():
    """Report whether this browser is signed in to the kitchen, plus the CSRF token.

    Unauthenticated callers use this endpoint to obtain the session CSRF token
    required on kitchen API POST requests.

    Returns:
        flask.Response: JSON with ``signed_in`` (bool: kitchen or manager
        session present) and ``csrf`` (the session CSRF token string).
    """
    return jsonify(
        signed_in=bool(session.get("kitchen") or session.get("manager")),
        csrf=session["csrf"],
    )


@bp.post("/login")
def login():
    """Sign in to the kitchen with the configured kitchen PIN.

    Expects a JSON body like ``{"pin": "..."}`` and compares it to the
    configured kitchen PIN in constant time.

    Side effects:
        On success sets ``session["kitchen"]``.

    Returns:
        flask.Response | tuple: JSON ``{"signed_in": true}`` on success; a
        JSON error with status 503 when no PIN is configured or 401 when the
        supplied PIN is missing, not a string, or incorrect.
    """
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
    """Sign out of the kitchen; a manager session is left as it was.

    Side effects:
        Removes the ``kitchen`` key from the session.

    Returns:
        flask.Response: JSON with ``signed_in`` (bool) reflecting whether a
        manager session remains.
    """
    session.pop("kitchen", None)
    return jsonify(signed_in=bool(session.get("manager")))


@bp.get("/statuses")
@kitchen_required
def statuses():
    """List every order status in display order.

    Requires a kitchen or manager session.

    Returns:
        flask.Response: JSON with ``statuses``, a list of ``code``/``name``/
        ``sort_order`` objects ordered by ``sort_order``.
    """
    return jsonify(statuses=db.statuses())


@bp.get("/orders")
@kitchen_required
def active_orders():
    """List pending and working orders, oldest first; ?status= filters to one.

    Requires a kitchen or manager session. An invalid ``status`` query value
    is surfaced as a 409 JSON error via the ``KitchenError`` handler.

    Returns:
        flask.Response: JSON with ``orders``, a list of order objects with
        their items and meal choices.
    """
    return jsonify(orders=db.active_orders(request.args.get("status") or None))


@bp.get("/orders/finished")
@kitchen_required
def finished_orders():
    """List orders finished in the last ?minutes= (default 15, max 240).

    Requires a kitchen or manager session.

    Returns:
        flask.Response | tuple: JSON with ``orders``, a list of order objects
        newest first, or a JSON error with status 400 when ``minutes`` is not
        an integer between 1 and 240.
    """
    minutes = request.args.get("minutes", 15, type=int)
    if minutes is None or not 1 <= minutes <= 240:
        return jsonify(error="Minutes must be between 1 and 240."), 400
    return jsonify(orders=db.recent_finished(minutes))


@bp.get("/orders/<int:order_id>")
@kitchen_required
def one_order(order_id):
    """Return one tracked order.

    Requires a kitchen or manager session. Untracked orders are answered by
    the ``OrderNotTracked`` handler with a 404 JSON error.

    Args:
        order_id (int): The order ID, from the URL.

    Returns:
        flask.Response: The JSON order object with its items and meal choices.
    """
    return jsonify(db.order(order_id))


@bp.post("/orders/<int:order_id>/status")
@kitchen_required
def change_status(order_id):
    """Move an order to the status in the JSON body, e.g. {"status": "working"}.

    Requires a kitchen or manager session. Invalid transitions are answered by
    the ``KitchenError`` handler (409) and untracked orders by the
    ``OrderNotTracked`` handler (404).

    Side effects:
        Updates the order's kitchen status and history (see
        ``db.set_status``).

    Args:
        order_id (int): The order to update, from the URL.

    Returns:
        flask.Response | tuple: The refreshed JSON order object, or a JSON
        error with status 400 when the body is not JSON carrying a string
        ``status`` field.
    """
    body = request.get_json(silent=True) or {}
    status = body.get("status")
    if not isinstance(status, str):
        return jsonify(error='Send JSON like {"status": "working"}.'), 400
    return jsonify(db.set_status(order_id, status))
