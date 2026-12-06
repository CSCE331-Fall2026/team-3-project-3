"""Customer ordering pages and API (a blueprint of the combined app in src/app.py).

Run from the repository root: flask --app src.app run
(flask --app src.customer.app run still works and starts the same combined app.)
"""

from uuid import UUID

from authlib.integrations.base_client.errors import OAuthError
from flask import (
    Blueprint,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
import psycopg
from requests.exceptions import RequestException

from . import db

bp = Blueprint(
    "customer",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)


def create_app(test_config=None):
    """Kept so existing commands and tests keep working; builds the combined app.

    Args:
        test_config (dict | None): Optional Flask config overrides, forwarded
            to the combined app factory.

    Returns:
        Flask: The combined application built by src.app.create_app.
    """
    from ..app import create_app as create_combined_app

    return create_combined_app(test_config)


def google():
    """Return the configured Google OAuth client.

    Returns:
        authlib.integrations.flask_client.FlaskOAuth2App: The "google"
        registration created in src.app.create_app, used to start and complete
        the sign-in flow.
    """
    return current_app.extensions["authlib.integrations.flask_client"].google


@bp.errorhandler(db.OrderError)
def invalid_order(error):
    """Return a safe conflict response for an invalid customer order.

    Args:
        error (db.OrderError): The validation failure raised while quoting or
            checking out a cart.

    Returns:
        tuple: JSON {"error": message} body with HTTP 409.
    """
    return jsonify(error=str(error)), 409


@bp.errorhandler(psycopg.Error)
@bp.errorhandler(RuntimeError)
def database_error(error):
    """Log the database failure and return a generic service-unavailable response.

    Only the exception type name is logged, so connection strings and query
    details never reach the client or the log message.

    Args:
        error (psycopg.Error | RuntimeError): The database or configuration
            failure.

    Returns:
        tuple: JSON {"error": generic message} body with HTTP 503.
    """
    current_app.logger.error(
        "Customer database operation failed: %s", type(error).__name__
    )
    return jsonify(
        error="The ordering service is unavailable. Please try again shortly."
    ), 503


@bp.get("/")
def index():
    """Render the customer ordering page with session and sign-in settings.

    Returns:
        str: Rendered index.html with the session CSRF token and a flag that
        enables the Google sign-in button only when OAuth credentials are
        configured.
    """
    return render_template(
        "index.html",
        csrf=session["csrf"],
        google_enabled=bool(
            current_app.config["GOOGLE_CLIENT_ID"]
            and current_app.config["GOOGLE_CLIENT_SECRET"]
        ),
    )


@bp.get("/images/<path:filename>")
def image(filename):
    """Serve a menu photo from the configured image directory.

    Args:
        filename (str): Image path relative to db.IMAGES (the pandaimages
            directory).

    Returns:
        Response: The image file with a one-day (86400s) cache lifetime.
    """
    return send_from_directory(db.IMAGES, filename, max_age=86400)


@bp.get("/api/menu")
def menu():
    """Return current menu items with prices, photos, availability, and nutrition.

    Returns:
        Response: JSON {"items": [...]} from db.read_menu().
    """
    return jsonify(items=db.read_menu())


@bp.get("/api/session")
def identity():
    """Return the current customer or guest identity and CSRF token.

    Side effect: drops a stale customer_id from the session when the account
    no longer exists in the database.

    Returns:
        Response: JSON with the account dict (or None), a guest flag, and the
        session CSRF token.
    """
    customer = (
        db.account(session["customer_id"]) if session.get("customer_id") else None
    )
    if session.get("customer_id") and not customer:
        session.pop("customer_id")
    return jsonify(
        customer=customer, guest=bool(session.get("guest")), csrf=session["csrf"]
    )


@bp.post("/auth/guest")
def guest():
    """Start guest ordering and clear any signed-in customer identity.

    Side effect: removes customer_id and sets the guest flag in the session.

    Returns:
        Response: JSON {"ok": true}.
    """
    session.pop("customer_id", None)
    session["guest"] = True
    return jsonify(ok=True)


@bp.post("/auth/logout")
def logout():
    # Keep browser_key so a timed-out checkout can still be recovered after signing out.
    """Clear the ordering identity while preserving checkout recovery information.

    Side effect: removes customer_id and guest from the session; browser_key is
    deliberately kept so an in-progress checkout can still replay its stored
    receipt after signing back in.

    Returns:
        Response: JSON {"ok": true}.
    """
    session.pop("customer_id", None)
    session.pop("guest", None)
    return jsonify(ok=True)


@bp.get("/auth/google")
def login():
    """Start Google authorization when OAuth credentials are configured.

    Returns:
        Response: Redirect to Google's authorization URL, or a redirect to the
        index page with auth_error=unconfigured when client credentials are
        missing.
    """
    config = current_app.config
    if not config["GOOGLE_CLIENT_ID"] or not config["GOOGLE_CLIENT_SECRET"]:
        return redirect(url_for(".index", auth_error="unconfigured"))
    callback_uri = config["GOOGLE_REDIRECT_URI"] or url_for(".callback", _external=True)
    return google().authorize_redirect(callback_uri)


@bp.get("/auth/google/callback")
def callback():
    """Verify the Google identity and associate it with the customer session.

    Requires a profile with a verified email from Google, then finds or creates
    the local customer record. On success, signs the customer in (replacing any
    guest flag); on any OAuth or verification failure, redirects to the index
    page with auth_error=failed without changing the session identity.

    Returns:
        Response: Redirect to the index page.
    """
    try:
        token = google().authorize_access_token()
        info = token.get("userinfo")
        if not info or not info.get("sub") or info.get("email_verified") is not True:
            raise ValueError("Google identity is not verified.")
        customer_id = db.google_customer(
            info["sub"], info.get("name") or "Panda customer", info.get("email")
        )
    except (OAuthError, ValueError, RequestException):
        return redirect(url_for(".index", auth_error="failed"))
    session.pop("guest", None)
    session["customer_id"] = customer_id
    return redirect(url_for(".index"))


def cart_body():
    """Read the JSON request body and reject non-object order requests.

    Returns:
        dict: The parsed request body.

    Raises:
        db.OrderError: If the body is missing or is not a JSON object.
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise db.OrderError("Invalid order request.")
    return body


@bp.post("/api/quote")
def quote():
    """Validate the submitted cart and return its current receipt without checkout.

    Also verifies the signed-in customer can cover any requested point
    redemption, but writes nothing to the database.

    Returns:
        Response: JSON receipt with lines, subtotal, tax, total, and an
        optional points_redeemed count.
    """
    body = cart_body()
    with db.connect() as conn:
        receipt, _ = db.validate_cart(conn, body.get("cart"))
        db.check_redemption(conn, receipt, session.get("customer_id"))
    return jsonify(receipt)


@bp.get("/api/orders")
def order_history():
    """Return recent web orders belonging to the signed-in customer.

    Returns:
        Response: JSON {"orders": [...]} newest first, or a 401 JSON error
        when no customer is signed in.
    """
    if not session.get("customer_id"):
        return jsonify(error="Log in to view your previous orders."), 401
    return jsonify(orders=db.recent_orders(session["customer_id"]))


@bp.post("/api/orders/<int:order_id>/reorder")
def reorder(order_id):
    """Restore an account-owned recent order and validate its current availability.

    Rebuilds a cart from the stored receipt lines and re-prices it against the
    live menu so removed or unavailable items fail before checkout.

    Args:
        order_id (int): Order identifier from the URL path.

    Returns:
        Response: JSON {"cart": ..., "quote": ...}, a 401 error when signed
        out, or a 404 error when the order is not in the customer's recent
        history.
    """
    if not session.get("customer_id"):
        return jsonify(error="Log in to reorder a previous order."), 401
    orders = db.recent_orders(session["customer_id"], order_id)
    if not orders:
        return jsonify(error="This order is not available in your recent orders."), 404
    cart = [
        {key: line[key] for key in ("id", "quantity", "selections")}
        for line in orders[0]["receipt"]["lines"]
    ]
    with db.connect() as conn:
        receipt, _ = db.validate_cart(conn, cart)
    return jsonify(cart=cart, quote=receipt)


@bp.post("/api/orders")
def order():
    """Validate checkout identity and retry keys before storing the customer order.

    Requires a signed-in or guest session and a UUID checkout_key for safe
    retries; the browser_key from the session binds the retry to this browser.
    The order itself is stored atomically by db.checkout.

    Returns:
        Response: JSON receipt with HTTP 201.

    Raises:
        db.OrderError: If the checkout_key is not a valid UUID.
    """
    if not session.get("customer_id") and not session.get("guest"):
        return jsonify(
            error="Log in or continue as a guest before placing your order."
        ), 401
    body = cart_body()
    try:
        checkout_key = UUID(body.get("checkout_key", ""))
    except (ValueError, TypeError, AttributeError):
        raise db.OrderError("Invalid checkout request. Please reload and try again.")
    receipt = db.checkout(
        body.get("cart"),
        session.get("customer_id"),
        checkout_key,
        UUID(session["browser_key"]),
        body.get("expected_total"),
        body.get("payment_method"),
    )
    return jsonify(receipt), 201
