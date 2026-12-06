"""Cashier and manager pages (Flask port of the Java CashierGUI / ManagerGUI).

Defines the ``staff`` blueprint: the mode-select screen, the PIN-gated manager login,
the session-cookie-backed cashier ticket flow, editable manager inventory/menu tables,
and the sales, usage, restock, profit-margin, and X-report pages. All database access
goes through ``src.staff.db`` and is torn down after each request.
"""

import hmac
import math
from datetime import datetime, timedelta
from decimal import Decimal
from functools import wraps
from zoneinfo import ZoneInfo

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
from markupsafe import Markup

from ..customer import db as customer_db
from ..customer import rewards
from . import db
from .db import DBError, DBUnavailable

bp = Blueprint(
    "staff",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/staff-assets",
)
bp.teardown_app_request(db.close_conn)

CATEGORIES = ["Appetizers", "Meals", "Extras", "Drinks"]
MENU_CATEGORIES = ["Appetizers", "Meals", "Entrees", "Sides", "Extras", "Drinks"]
# Size suffixes used to group drinks ("NAME - SIZE"); MEDDIUM is a typo in the data
SIZES = ["KIDS", "SMALL", "MEDIUM", "MEDDIUM", "LARGE"]
SIZE_ORDER = {"KIDS": 0, "SMALL": 1, "MEDIUM": 2, "MEDDIUM": 2, "LARGE": 3}
MAX_CART_LINES = 30  # keeps the session cookie well under the 4 KB browser limit
DB_ERRORS = (DBError, psycopg.Error)


@bp.app_template_filter("money")
def money(v):
    """Round a monetary value to cents.

    Jinja filter that renders negative amounts with a leading ``-$`` (for example
    refund-style report rows).

    Args:
        v (float | None): Amount in dollars; ``None`` is treated as zero.

    Returns:
        str: Formatted currency text such as ``$1,234.56`` or ``-$2.00``.
    """
    v = v or 0
    return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"


@bp.app_template_filter("num")
def num(v):
    """Format a number for staff table display.

    Args:
        v (float | None): Quantity or amount; ``None`` is treated as zero.

    Returns:
        str: The value with thousands separators and two decimal places.
    """
    return f"{(v or 0):,.2f}"


@bp.app_template_filter("pct")
def pct(v):
    """Format a percentage for staff report display.

    Args:
        v (float | None): Percentage value, or ``None`` when undefined (for example
            zero revenue).

    Returns:
        str: One-decimal percentage text, or ``"--"`` when ``v`` is ``None``.
    """
    return "--" if v is None else f"{v:.1f}%"


@bp.errorhandler(DBUnavailable)
def db_unavailable(_exc):
    """Render a safe error page for an unavailable staff database.

    Args:
        _exc (DBUnavailable): The raised exception; only its type matters.

    Returns:
        tuple: Rendered ``staff/error.html`` template with HTTP status 503.
    """
    return render_template(
        "staff/error.html",
        title="Can't reach the database",
        message="Check the database settings in .env and try again.",
    ), 503


def today():
    """Return the current date in the restaurant timezone.

    Report defaults use the configured store timezone rather than server-local time.

    Returns:
        date: Today's date in ``customer_db.timezone_name()``.
    """
    return datetime.now(ZoneInfo(customer_db.timezone_name())).date()


# ---------------------------------------------------------------------------
# Mode select + manager PIN
# ---------------------------------------------------------------------------


@bp.route("/staff")
def mode_select():
    """Render the page linking customer, cashier, and manager interfaces.

    Returns:
        str: Rendered ``staff/mode_select.html``.
    """
    return render_template("staff/mode_select.html")


@bp.route("/manager/login", methods=["GET", "POST"])
def manager_login():
    """Validate the submitted manager PIN and open the manager session.

    GET renders the PIN form. POST compares the submitted PIN against the configured
    ``MANAGER_PIN`` in constant time; on success it flags the session as a manager,
    discards any in-progress cashier cart, and redirects to the inventory page. A
    wrong PIN re-renders the form with an error flash.

    Returns:
        str | Response: The PIN form, or a redirect to the manager inventory page.

    Side effects: sets ``session["manager"]`` and clears ``session["staff_cart"]`` on
        successful login.
    """
    if request.method == "POST":
        if hmac.compare_digest(
            request.form.get("pin", ""), current_app.config["MANAGER_PIN"]
        ):
            session["manager"] = True
            session.pop("staff_cart", None)  # switching mode discards the current order
            session.pop("staff_redemption", None)
            session.pop("staff_reward_customer", None)
            return redirect(url_for(".inventory_page"))
        flash("Incorrect PIN.", "error")
    return render_template("staff/pin.html")


@bp.route("/manager/logout")
def manager_logout():
    """Clear manager authorization and return to mode selection.

    Returns:
        Response: Redirect to the mode-select page.

    Side effects: removes the ``manager`` flag from the session.
    """
    session.pop("manager", None)
    return redirect(url_for(".mode_select"))


def manager_required(view):
    """Wrap a view so it requires an authenticated manager session.

    Args:
        view (Callable): The Flask view to protect.

    Returns:
        Callable: A decorator-produced wrapper that redirects non-manager sessions to
            the PIN page and otherwise calls the view unchanged.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        """Check manager authorization before invoking the protected view.

        Returns:
            str | Response: A redirect to the PIN page when the session is not a
                manager's, otherwise the wrapped view's response.
        """
        if not session.get("manager"):
            return redirect(url_for(".manager_login"))
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------------------
# Cashier
# ---------------------------------------------------------------------------
# Session cart lines are {key, menu_item_id, selections, qty, price}; descriptions are
# rebuilt from MenuItem names when the page renders, to keep the cookie small.


def base_name(name):
    """'COCA-COLA - SMALL' -> 'COCA-COLA'; unchanged if there is no size suffix.

    Args:
        name (str): Menu item name, optionally ending in ``" - <SIZE>"``.

    Returns:
        str: The name with a recognized size suffix stripped, used to group drinks.
    """
    head, sep, suffix = name.rpartition(" - ")
    return head if sep and suffix in SIZES else name


def size_label(name):
    """Extract the drink size suffix for cashier display.

    Args:
        name (str): Menu item name ending in a size suffix.

    Returns:
        str: Capitalized size label; the ``MEDDIUM`` typo in the data is shown as
            ``Medium``.
    """
    s = name.rpartition(" - ")[2]
    return ("MEDIUM" if s == "MEDDIUM" else s).capitalize()


def cart():
    """Return the current staff session cart.

    Returns:
        list[dict]: The mutable cart line list stored in the session cookie.

    Side effects: creates the ``staff_cart`` session list on first use.
    """
    return session.setdefault("staff_cart", [])


def find_line(key):
    """Find a staff cart line by its unique key.

    Args:
        key (int): Line key previously allocated by ``new_key``.

    Returns:
        dict | None: The matching cart line, or ``None`` when the key is unknown.
    """
    return next((line for line in cart() if line["key"] == key), None)


def new_key():
    """Allocate a unique key for a new staff cart line.

    Returns:
        int: A per-session increasing line identifier.

    Side effects: increments the ``staff_next_line`` counter stored in the session.
    """
    session["staff_next_line"] = session.get("staff_next_line", 0) + 1
    return session["staff_next_line"]


def cart_totals(lines, discount=0):
    """Calculate subtotal, tax, and total for staff ticket lines.

    Args:
        lines (list[dict]): Cart lines with ``price`` and ``qty``.
        discount (float): Base meal price covered by points.

    Returns:
        dict: ``subtotal``, ``tax`` (at the shared customer ``TAX_RATE``), and
            ``total``.
    """
    sub = sum(line["price"] * line["qty"] for line in lines) - discount
    tax = sub * float(customer_db.TAX_RATE)
    return {"subtotal": sub, "tax": tax, "total": sub + tax}


def describe(lines):
    """Ticket text for each line: 'PLATE / FRIED RICE / ORANGE CHICKEN'.

    Looks up every referenced menu item name in one query so descriptions can be
    rebuilt without storing names in the session cookie.

    Args:
        lines (list[dict]): Cart lines with ``menu_item_id`` and ``selections``.

    Returns:
        list[dict]: Copies of the lines with an added ``description`` joining the
            base item and component names (unknown IDs fall back to ``#<id>``) and
            a ``reward_cost`` in points for single-quantity meals eligible for
            redemption, ``None`` otherwise.
    """
    names = db.ticket_item_names(lines)
    return [
        dict(
            line,
            reward_cost=rewards.redemption_cost(names.get(line["menu_item_id"], ""))
            if line["selections"] and line["qty"] == 1
            else None,
            description=" / ".join(
                names.get(i, f"#{i}")
                for i in [line["menu_item_id"], *line["selections"]]
            ),
        )
        for line in lines
    ]


def back_to_cashier(category=None, **args):
    """Redirect to the cashier while preserving the selected category.

    Args:
        category (str, optional): Category tab to show; defaults to the request's
            ``category`` value or ``"Meals"``.
        **args: Extra query parameters (for example ``drink``) to carry along.

    Returns:
        Response: Redirect to the cashier page.
    """
    category = category or request.values.get("category", "Meals")
    return redirect(url_for(".cashier", category=category, **args))


def render_cashier(category, **extra):
    """Render the cashier with cart totals and category-specific data.

    If menu item names cannot be loaded, the page still renders with ``Item #<id>``
    descriptions and an error flash instead of failing.

    Args:
        category (str): Active category tab.
        **extra: Additional template context (tiles, meal picker, editor state).

    Returns:
        str: Rendered ``staff/cashier.html``.
    """
    lines = cart()
    redemption = session.get("staff_redemption")
    try:
        described = describe(lines)
    except psycopg.Error as exc:
        flash("Error loading ticket: " + db.error_message(exc), "error")
        described = [
            dict(line, description=f"Item #{line['menu_item_id']}") for line in lines
        ]
    return render_template(
        "staff/cashier.html",
        categories=CATEGORIES,
        category=category,
        lines=described,
        totals=cart_totals(lines, redemption["discount"] if redemption else 0),
        redemption=redemption,
        reward_customer=reward_customer_id(),
        **extra,
    )


def add_line(line):
    """Validates combined stock for the cart plus a new line, then adds it.

    Args:
        line (dict): New cart line with ``key``, ``menu_item_id``, ``selections``,
            ``qty``, and ``price``.

    Raises:
        DBError: If the ticket already has ``MAX_CART_LINES`` lines or the combined
            cart fails stock validation.

    Side effects: appends to the session cart and marks the session modified.
    """
    lines = cart()
    if len(lines) >= MAX_CART_LINES:
        raise DBError(f"A ticket can have at most {MAX_CART_LINES} lines.")
    db.validate_cart(lines + [line])
    lines.append(line)
    session.modified = True


@bp.route("/cashier")
def cashier():
    """Show the cashier menu or the selected drink-size group.

    Reads the ``category`` and ``drink`` query parameters; drinks sharing a base name
    collapse into one group tile, and choosing a group shows its sizes in size order.

    Returns:
        str: Rendered cashier page with the category's item and group tiles.
    """
    category = request.args.get("category", "Meals")
    if category not in CATEGORIES:
        category = "Meals"
    try:
        items = db.menu_for_category(category)
    except psycopg.Error as exc:
        flash("Error loading menu: " + db.error_message(exc), "error")
        items = []

    tiles = []
    drink = request.args.get("drink")
    if category == "Drinks":
        groups = {}
        for it in items:
            groups.setdefault(base_name(it["name"]), []).append(it)
        if drink and drink in groups:
            sizes = sorted(
                groups[drink],
                key=lambda i: SIZE_ORDER.get(i["name"].rpartition(" - ")[2], 4),
            )
            tiles = [dict(kind="item", label=size_label(i["name"]), **i) for i in sizes]
        else:
            drink = None
            for base, group in groups.items():
                if len(group) == 1:
                    tiles.append(dict(kind="item", label=group[0]["name"], **group[0]))
                else:
                    tiles.append({"kind": "group", "label": base})
    else:
        tiles = [dict(kind="item", label=i["name"], **i) for i in items]
    return render_cashier(category, tiles=tiles, drink=drink)


@bp.route("/cashier/meal/<int:item_id>")
def cashier_meal(item_id):
    """Side/entree picker for a meal (replaces the Swing combo-box dialog).

    Args:
        item_id (int): Menu item ID of the meal being customized.

    Returns:
        str | Response: The cashier page with side/entree slots for the meal, or a
            redirect back to the cashier when the item is not a meal or cannot be
            loaded.
    """
    category = request.args.get("category", "Meals")
    try:
        item = db.active_menu_item(item_id)
        if item["entree_count"] <= 0:
            return back_to_cashier(category)
        entrees = db.meal_options("Entrees")
        slots = [("Side", db.meal_options("Sides"))]
        slots += [
            (f"Entree {n}", entrees) for n in range(1, int(item["entree_count"]) + 1)
        ]
    except DB_ERRORS as exc:
        flash(db.error_message(exc), "error")
        return back_to_cashier(category)
    return render_cashier(category, meal=item, slots=slots)


@bp.route("/cashier/add", methods=["POST"])
def cashier_add():
    """Validate and add a standalone item or customized meal to the ticket.

    For meals, every side/entree slot must be filled with an item still offered for
    that slot; the combined cart is stock-validated before the line is added.

    Returns:
        Response: Redirect back to the cashier, keeping the selected drink group.

    Side effects: appends a line to the session cart on success; flashes an error
        otherwise.
    """
    try:
        item = db.active_menu_item(int(request.form["menu_item_id"]))
        selections = []
        count = int(item["entree_count"])
        if count > 0:
            chosen = request.form.getlist("selection")
            if len(chosen) != count + 1:
                raise DBError("Choose a side and every entree for this meal.")
            pools = [db.meal_options("Sides")] + [db.meal_options("Entrees")] * count
            for pick, options in zip(chosen, pools):
                match = next((o for o in options if str(o["id"]) == pick), None)
                if match is None:
                    raise DBError("A selected item is no longer available.")
                selections.append(match["id"])
        add_line(
            {
                "key": new_key(),
                "menu_item_id": item["id"],
                "selections": selections,
                "qty": 1,
                "price": item["price"],
            }
        )
    except (*DB_ERRORS, ValueError, KeyError) as exc:
        flash("Cannot add item: " + db.error_message(exc), "error")
    return back_to_cashier(drink=request.form.get("drink") or None)


@bp.route("/cashier/remove/<int:key>", methods=["POST"])
def cashier_remove(key):
    """Remove the selected ticket line and save the updated staff cart.

    Args:
        key (int): Key of the cart line to remove.

    Returns:
        Response: Redirect back to the cashier. Unknown keys are ignored.

    Side effects: decrements the line's quantity, or removes it entirely at quantity
        one, and marks the session modified. Removing or shrinking the redeemed line
        drops the pending redemption, and emptying the cart detaches the rewards
        account.
    """
    line = find_line(key)
    if line:
        if session.get("staff_redemption", {}).get("key") == key:
            session.pop("staff_redemption")
        if line["qty"] > 1:
            line["qty"] -= 1
        else:
            cart().remove(line)
        if not cart():
            session.pop("staff_reward_customer", None)
        session.modified = True
    return back_to_cashier()


@bp.route("/cashier/duplicate/<int:key>", methods=["POST"])
def cashier_duplicate(key):
    """Copies a ticket line (meal selections included) as a new line; stock is re-validated.

    Args:
        key (int): Key of the cart line to copy.

    Returns:
        Response: Redirect back to the cashier.

    Side effects: appends the copy to the session cart on success; flashes an error
        when validation fails.
    """
    line = find_line(key)
    if line:
        try:
            add_line(
                dict(line, key=new_key(), qty=1, selections=list(line["selections"]))
            )
        except DB_ERRORS as exc:
            flash("Cannot duplicate item: " + db.error_message(exc), "error")
    return back_to_cashier()


def meal_editor(line, components):
    """Data for editing a bowl/plate: names, kinds, standalone prices, and live price.

    Args:
        line (dict): Cart line being edited; its ``menu_item_id`` is the meal base.
        components (list[int]): Menu item IDs currently chosen for the meal.

    Returns:
        dict: Editor context with the line, the meal record, side/entree ``options``,
            per-component ``rows`` (extra components carry their surcharge),
            ``kinds``, the computed ``price``, and the working ``components`` list.

    Raises:
        DBError: If the meal base is no longer active or a chosen component is no
            longer available.
    """
    meal = db.active_menu_item(line["menu_item_id"])
    options = {cat: db.meal_options(cat) for cat in ("Sides", "Entrees")}
    kinds = {o["id"]: cat for cat, opts in options.items() for o in opts}
    prices = {o["id"]: o["price"] for opts in options.values() for o in opts}
    names = {o["id"]: o["name"] for opts in options.values() for o in opts}
    if any(c not in kinds for c in components):
        raise DBError(
            "A component of this meal is no longer available. Remove the line and add it again."
        )
    free = {"Sides": 1, "Entrees": int(meal["entree_count"])}
    rows = []
    for c in components:
        kind = kinds[c]
        extra = free[kind] == 0
        if not extra:
            free[kind] -= 1
        rows.append({"id": c, "name": names[c], "extra": prices[c] if extra else None})
    price = db.meal_price(
        meal["price"], int(meal["entree_count"]), components, kinds, prices
    )
    return {
        "line": line,
        "meal": meal,
        "options": options,
        "rows": rows,
        "kinds": kinds,
        "price": price,
        "components": components,
    }


@bp.route("/cashier/edit/<int:key>", methods=["GET", "POST"])
def cashier_edit(key):
    """Edit a bowl/plate in place: remove components (keeping at least one side and one
    entree) or add extra sides/entrees at their standalone prices.

    GET shows the current selections; POST applies one ``op`` (``remove-<i>``,
    ``add-Sides``/``add-Entrees``, or ``save``) and re-renders with the live price.
    Saving re-validates stock for the whole cart before updating the line.

    Args:
        key (int): Key of the cart line being edited.

    Returns:
        str | Response: The cashier page with the meal editor, or a redirect back to
            the cashier when the line is missing, not a meal, or saved successfully.

    Side effects: on ``save`` replaces the line's selections and price in the session
        cart and marks the session modified. If the edited line had a reward applied,
        the redemption is dropped with a flash so the cashier re-applies it against
        the new price.
    """
    category = request.values.get("category", "Meals")
    line = find_line(key)
    if line is None:
        return back_to_cashier(category)
    if not line["selections"]:
        flash("That line is not a bowl or plate. Select a meal to edit.", "error")
        return back_to_cashier(category)
    error = None
    try:
        if request.method == "GET":
            components = list(line["selections"])
        else:
            components = [int(c) for c in request.form.getlist("comp")]
        editor = meal_editor(line, components)
        if request.method == "POST":
            op = request.form.get("op", "")
            if op.startswith("remove-"):
                i = int(op[len("remove-") :])
                kind = editor["kinds"][components[i]]
                if sum(1 for c in components if editor["kinds"][c] == kind) == 1:
                    error = "A meal must keep at least one side and one entree."
                else:
                    components.pop(i)
            elif op in ("add-Sides", "add-Entrees"):
                cat = op[len("add-") :]
                pick = int(request.form.get(f"pick-{cat}", ""))
                if pick not in {o["id"] for o in editor["options"][cat]}:
                    raise DBError("That item is no longer available.")
                components.append(pick)
            elif op == "save":
                edited = dict(line, selections=components, price=editor["price"])
                db.validate_cart([edited if l["key"] == key else l for l in cart()])
                line.update(selections=components, price=editor["price"])
                if session.get("staff_redemption", {}).get("key") == key:
                    session.pop("staff_redemption")
                    flash("Meal updated. Apply the reward again to redeem it.", "success")
                session.modified = True
                return back_to_cashier(category)
            editor = meal_editor(line, components)
    except (ValueError, IndexError):
        return back_to_cashier(category)
    except DB_ERRORS as exc:
        if request.method == "GET":
            flash("Cannot edit meal: " + db.error_message(exc), "error")
            return back_to_cashier(category)
        error = db.error_message(exc)
        try:
            editor = meal_editor(line, components)
        except DB_ERRORS as exc2:
            flash("Cannot edit meal: " + db.error_message(exc2), "error")
            return back_to_cashier(category)
    return render_cashier(category, editor=editor, edit_error=error)


def reward_customer_id():
    """Return the attached account, including tickets with an older redemption.

    Returns:
        int | None: The session's ``staff_reward_customer``, falling back to the
        account recorded on a pending redemption; ``None`` when no account is
        attached.
    """
    return session.get(
        "staff_reward_customer", session.get("staff_redemption", {}).get("customer_id")
    )


@bp.post("/cashier/reward/customer")
def cashier_reward_customer():
    """Attach an account for earning points or remove it and its redemption.

    Form fields: ``email`` of the customer's rewards account, or ``action=clear``
    to detach. Attaching requires a non-empty ticket so a stray submission does
    nothing; any pending redemption is dropped because it was validated against
    the previous account.

    Returns:
        Response: Redirect back to the cashier with a success or error flash.

    Side effects: sets or clears ``staff_reward_customer`` (and
        ``staff_redemption`` on clear or re-attach) in the session.
    """
    if request.form.get("action") == "clear":
        session.pop("staff_reward_customer", None)
        session.pop("staff_redemption", None)
        return back_to_cashier()
    email = request.form.get("email", "").strip()
    if not cart() or not email:
        flash("Add an item and enter the customer email.", "error")
        return back_to_cashier()
    try:
        customer_id = db.reward_customer(email)
    except DB_ERRORS as exc:
        flash("Cannot attach rewards account: " + db.error_message(exc), "error")
    else:
        session["staff_reward_customer"] = customer_id
        session.pop("staff_redemption", None)
    return back_to_cashier()


@bp.post("/cashier/reward")
def cashier_reward():
    """Apply or clear a meal redemption before the cashier confirms checkout.

    Form fields: ``line`` (ticket line key) of the meal to redeem, or
    ``action=clear`` to drop the pending redemption while keeping the account
    attached. The meal's point cost and the account balance are validated at
    apply time and again inside the checkout transaction.

    Returns:
        Response: Redirect back to the cashier with a success or error flash.

    Side effects: stores the validated terms as ``staff_redemption`` in the
        session, or removes them on clear.
    """
    if request.form.get("action") == "clear":
        customer_id = reward_customer_id()
        if customer_id is not None:
            session["staff_reward_customer"] = customer_id
        session.pop("staff_redemption", None)
        return back_to_cashier()
    customer_id = reward_customer_id()
    key = request.form.get("line", type=int)
    line = find_line(key)
    if customer_id is None or not line:
        flash("Attach a rewards account and choose a meal.", "error")
        return back_to_cashier()
    try:
        terms = db.reward_terms(line)
        db.check_reward_balance(customer_id, terms["points"])
    except DB_ERRORS as exc:
        flash("Cannot apply reward: " + db.error_message(exc), "error")
    else:
        session["staff_redemption"] = dict(terms, key=key, customer_id=customer_id)
    return back_to_cashier()


@bp.route("/cashier/checkout", methods=["POST"])
def cashier_checkout():
    """Validate and store the staff order before clearing its session cart.

    An empty ticket is rejected with a flash; otherwise the order total (subtotal plus
    tax, rounded to cents) is written with the cart lines.

    Returns:
        Response: Redirect back to the cashier with a success or error flash.

    Side effects: writes the order, applies any redemption, and awards points to
        the attached account (via ``db.checkout``), then empties the session cart
        and detaches the rewards account on success; on failure the cart and
        account are kept so the cashier can retry. Success flashes report points
        redeemed and earned.
    """
    lines = cart()
    if not lines:
        flash("The order is empty.", "error")
        return back_to_cashier()
    redemption = session.get("staff_redemption")
    discount = redemption["discount"] if redemption else 0
    totals = cart_totals(lines, discount)
    total = round(totals["total"], 2)
    try:
        order_id, points_earned = db.checkout(
            lines,
            total,
            redemption=redemption,
            customer_id=reward_customer_id(),
            subtotal=totals["subtotal"],
            browser_key=session["browser_key"],
        )
    except DB_ERRORS as exc:
        flash("Order failed: " + db.error_message(exc), "error")
        return back_to_cashier()
    session["staff_cart"] = []
    session.pop("staff_redemption", None)
    session.pop("staff_reward_customer", None)
    if redemption:
        flash(f"Redeemed {redemption['points']:,} points.", "success")
    flash(
        f"Order #{order_id} submitted. Total: {money(total)}. Thank you, have a nice day!",
        "success",
    )
    if points_earned:
        flash(f"Earned {points_earned:,} points.", "success")
    return back_to_cashier()


# ---------------------------------------------------------------------------
# Manager: editable tables (Inventory / Menu)
# ---------------------------------------------------------------------------


def parse_non_negative(text, integer=False):
    """Parse a finite nonnegative number and optionally require an integer.

    Args:
        text (str | None): Raw form value.
        integer (bool): When ``True``, parse as ``int`` instead of ``float``.

    Returns:
        int | float | None: The parsed value, or ``None`` when it is missing, not
            numeric, negative, or non-finite.
    """
    try:
        v = int(text.strip()) if integer else float(text.strip())
    except (ValueError, AttributeError):
        return None
    if v < 0 or (not integer and not math.isfinite(v)):
        return None
    return v


def collect_changes(form):
    """Reads value_<id> / orig_<id> pairs; returns ({id: new value}, error).

    Only values that differ from their submitted original are collected, so untouched
    rows produce no updates. New values are rounded to cents before comparing.

    Args:
        form: The submitted form mapping (``request.form``).

    Returns:
        tuple: ``(changes, error)`` — a dict of row ID to new value plus an error
            message (``None`` on success). On a parse failure, ``changes`` is ``None``.
    """
    changes = {}
    for key, raw in form.items():
        if not key.startswith("value_"):
            continue
        item_id = int(key[len("value_") :])
        new = parse_non_negative(raw)
        if new is None:
            return None, "Values must be non-negative numbers."
        new = round(new, 2)
        if new != float(form.get(f"orig_{item_id}", "nan")):
            changes[item_id] = new
    return changes, None


def save_table(store):
    """Validate submitted table edits and pass them to the supplied store function.

    Args:
        store (Callable[[dict], None]): Function persisting ``{row_id: new value}``
            (for example ``db.update_quantities`` or ``db.update_prices``).

    Side effects: writes the changes to the database on success and flashes a
        success, info, or error message describing the outcome.
    """
    changes, err = collect_changes(request.form)
    if err:
        flash(err, "error")
    elif not changes:
        flash("No changes to save.", "info")
    else:
        try:
            store(changes)
            flash(f"Saved {len(changes)} change(s).", "success")
        except DB_ERRORS as exc:
            flash("Save failed: " + db.error_message(exc), "error")


@bp.route("/manager/inventory", methods=["GET", "POST"])
@manager_required
def inventory_page():
    """Render active inventory and process manager quantity edits.

    POST saves submitted quantity changes and redirects (post/redirect/get); GET lists
    active items with low-stock flags. Requires a manager session.

    Returns:
        str | Response: Rendered inventory table, or a redirect after saving.
    """
    if request.method == "POST":
        save_table(db.update_quantities)
        return redirect(url_for(".inventory_page"))
    try:
        items = db.fetch_inventory()
    except DB_ERRORS as exc:
        flash("Error loading inventory: " + db.error_message(exc), "error")
        items = []
    return render_template(
        "staff/manager/inventory.html", page="Inventory", items=items
    )


@bp.route("/manager/inventory/<int:item_id>/discontinue", methods=["POST"])
@manager_required
def inventory_discontinue(item_id):
    """Discontinue the selected inventory ingredient.

    Args:
        item_id (int): ID of the ingredient to mark inactive.

    Returns:
        Response: Redirect to the inventory page with a success or error flash.

    Side effects: sets the item inactive in the database on success; its history is
        retained.
    """
    name = request.form.get("name", "Item")
    try:
        db.discontinue_inventory_item(item_id)
        flash(f'"{name}" was discontinued from inventory.', "success")
    except DB_ERRORS as exc:
        flash("Could not discontinue item: " + db.error_message(exc), "error")
    return redirect(url_for(".inventory_page"))


@bp.route("/manager/inventory/add", methods=["GET", "POST"])
@manager_required
def inventory_add():
    """Render and process the manager form for a new inventory ingredient.

    POST validates name, unit, threshold, starting quantity, and shelf life before
    inserting; validation failures re-render the form with an inline error.

    Returns:
        str | Response: The add-item form, or a redirect to the inventory page after
            a successful insert.

    Side effects: inserts a new inventory row on success.
    """
    form = request.form
    error = None
    if request.method == "POST":
        name, unit = form.get("name", "").strip(), form.get("unit", "").strip()
        threshold = parse_non_negative(form.get("threshold", ""))
        quantity = parse_non_negative(form.get("quantity", ""))
        shelf = parse_non_negative(form.get("shelf_life", ""), integer=True)
        if not name:
            error = "Item name is required."
        elif len(name) > 100:
            error = "Item name is too long (max 100 characters)."
        elif not unit:
            error = "Unit is required."
        elif len(unit) > 20:
            error = "Unit is too long (max 20 characters)."
        elif threshold is None:
            error = "Minimum threshold must be a non-negative number."
        elif quantity is None:
            error = "Starting quantity must be a non-negative number."
        elif shelf is None:
            error = "Shelf life must be a non-negative whole number."
        else:
            try:
                db.insert_item(name, unit, threshold, quantity, shelf)
                flash(f'"{name}" was added to inventory.', "success")
                return redirect(url_for(".inventory_page"))
            except DB_ERRORS as exc:
                error = "Add failed: " + db.error_message(exc)
    return render_template(
        "staff/manager/add_item.html", page="Inventory", form=form, error=error
    )


@bp.route("/manager/inventory/reactivate", methods=["GET", "POST"])
@manager_required
def inventory_reactivate():
    """Render and process restoration of discontinued inventory.

    GET lists discontinued items (redirecting with an info flash when there are none);
    POST reactivates the chosen item with a validated starting quantity.

    Returns:
        str | Response: The reactivate form, or a redirect to the inventory page.

    Side effects: restores the selected item to active with a new quantity on success.
    """
    error = None
    try:
        inactive = db.fetch_inventory(active=False)
    except DB_ERRORS as exc:
        flash(
            "Could not load discontinued inventory items: " + db.error_message(exc),
            "error",
        )
        return redirect(url_for(".inventory_page"))
    if not inactive:
        flash("There are no discontinued inventory items to reactivate.", "info")
        return redirect(url_for(".inventory_page"))
    if request.method == "POST":
        item = next(
            (i for i in inactive if str(i["id"]) == request.form.get("item_id")), None
        )
        qty = parse_non_negative(request.form.get("quantity", ""))
        if item is None:
            error = "Select an inventory item."
        elif qty is None:
            error = "Starting quantity must be a non-negative number."
        else:
            try:
                db.reactivate_inventory_item(item["id"], qty)
                flash(f'"{item["name"]}" was reactivated.', "success")
                return redirect(url_for(".inventory_page"))
            except DB_ERRORS as exc:
                error = "Reactivation failed: " + db.error_message(exc)
    return render_template(
        "staff/manager/reactivate.html",
        page="Inventory",
        items=inactive,
        error=error,
        form=request.form,
    )


@bp.route("/manager/menu", methods=["GET", "POST"])
@manager_required
def menu_page():
    """Render active menu items and process manager price edits.

    POST saves submitted price changes and redirects (post/redirect/get); GET lists
    active items. Requires a manager session.

    Returns:
        str | Response: Rendered menu price table, or a redirect after saving.
    """
    if request.method == "POST":
        save_table(db.update_prices)
        return redirect(url_for(".menu_page"))
    try:
        items = db.fetch_menu_items()
    except DB_ERRORS as exc:
        flash("Error loading menu prices: " + db.error_message(exc), "error")
        items = []
    return render_template("staff/manager/menu.html", page="Menu", items=items)


@bp.route("/manager/menu/<int:item_id>/discontinue", methods=["POST"])
@manager_required
def menu_discontinue(item_id):
    """Discontinue the selected menu item.

    Args:
        item_id (int): ID of the menu item to mark inactive.

    Returns:
        Response: Redirect to the menu page with a success or error flash.

    Side effects: sets the item inactive in the database on success; its recipe and
        order history are retained.
    """
    name = request.form.get("name", "Item")
    try:
        db.discontinue_menu_item(item_id)
        flash(f'"{name}" was discontinued.', "success")
    except DB_ERRORS as exc:
        flash("Could not discontinue menu item: " + db.error_message(exc), "error")
    return redirect(url_for(".menu_page"))


@bp.route("/manager/menu/reactivate", methods=["GET", "POST"])
@manager_required
def menu_reactivate():
    """Render and process restoration of discontinued menu items.

    GET lists discontinued items (redirecting with an info flash when there are none);
    POST reactivates the chosen item, keeping its stored recipe.

    Returns:
        str | Response: The reactivate form, or a redirect to the menu page.

    Side effects: restores the selected menu item to active on success.
    """
    error = None
    try:
        inactive = db.fetch_menu_items(active=False)
    except DB_ERRORS as exc:
        flash(
            "Could not load discontinued menu items: " + db.error_message(exc), "error"
        )
        return redirect(url_for(".menu_page"))
    if not inactive:
        flash("There are no discontinued menu items to reactivate.", "info")
        return redirect(url_for(".menu_page"))
    if request.method == "POST":
        item = next(
            (i for i in inactive if str(i["id"]) == request.form.get("item_id")), None
        )
        if item is None:
            error = "Select a discontinued menu item."
        else:
            try:
                db.reactivate_menu_item(item["id"])
                flash(f'"{item["name"]}" was reactivated.', "success")
                return redirect(url_for(".menu_page"))
            except DB_ERRORS as exc:
                error = "Reactivation failed: " + db.error_message(exc)
    return render_template(
        "staff/manager/reactivate_menu.html",
        page="Menu",
        items=inactive,
        error=error,
        form=request.form,
    )


def parse_recipe(form, inventory):
    """Read valid, nonblank ingredient quantities from the menu form.

    Args:
        form: The submitted form mapping (``request.form``), using ``qty_<id>``
            fields.
        inventory (list[dict]): Ingredient rows from ``db.fetch_menu_recipe`` or
            ``db.fetch_inventory``; blank fields and unknown IDs are skipped here.

    Returns:
        dict: Mapping of ``InventoryID`` to ``Decimal`` quantity for every nonblank,
            valid field.

    Raises:
        DBError: If any supplied quantity is not positive, exceeds 9,999,999.999, or
            has more than three decimal places.
    """
    ingredients = {}
    for inv in inventory:
        value = form.get(f"qty_{inv['id']}", "").strip()
        if not value:
            continue
        if not db.valid_recipe_qty(value):
            raise DBError(
                f"Quantity for {inv['name']} must be positive, at most "
                "9,999,999.999, with at most three decimal places."
            )
        ingredients[inv["id"]] = Decimal(value)
    return ingredients


@bp.route("/manager/menu/<int:item_id>/edit", methods=["GET", "POST"])
@manager_required
def menu_edit(item_id):
    """Render and save the classification and recipe of an active menu item.

    GET renders the current category, entree count, and recipe. POST validates the
    category (meals also require a valid included-entree count), rejects quantities
    for ingredients no longer offered, and atomically replaces the recipe.

    Args:
        item_id (int): ID of the menu item to edit.

    Returns:
        str | Response: The edit form, or a redirect to the menu page after a
            successful save (or when the item cannot be opened).

    Side effects: updates the item's category/entree count and replaces its recipe in
        the database on success.
    """
    try:
        item = db.active_menu_item(item_id)
        inventory = db.fetch_menu_recipe(item_id)
    except DB_ERRORS as exc:
        flash("Could not open menu item: " + db.error_message(exc), "error")
        return redirect(url_for(".menu_page"))

    form = {
        f"qty_{inv['id']}": inv["qty"] for inv in inventory if inv["qty"] is not None
    }
    form.update(category=item["category"], entree_count=item["entree_count"] or 1)
    error = None
    if request.method == "POST":
        form = request.form
        category = form.get("category")
        try:
            if category not in MENU_CATEGORIES:
                raise DBError("Choose a classification.")
            entree_count = 0
            if category == "Meals":
                count = form.get("entree_count", str(item["entree_count"] or 1))
                if count not in {"1", "2", "3", str(item["entree_count"] or 1)}:
                    raise DBError("Enter the number of included entrees for this meal.")
                entree_count = int(count)
            known_fields = {f"qty_{inv['id']}" for inv in inventory}
            if any(
                key.startswith("qty_") and value.strip() and key not in known_fields
                for key, value in form.items()
            ):
                raise DBError("A selected ingredient is no longer available.")
            ingredients = parse_recipe(form, inventory)
            db.update_menu_item(item_id, category, entree_count, ingredients)
            flash(f'"{item["name"]}" was updated.', "success")
            return redirect(url_for(".menu_page"))
        except DB_ERRORS as exc:
            error = db.error_message(exc)
    return render_template(
        "staff/manager/add_menu_item.html",
        page="Menu",
        item=item,
        form=form,
        error=error,
        inventory=inventory,
        categories=MENU_CATEGORIES,
    )


@bp.route("/manager/menu/add", methods=["GET", "POST"])
@manager_required
def menu_add():
    """Render and validate the manager form for a menu item and its recipe.

    POST validates name, price, category, and ingredient quantities, then inserts the
    item (reactivating a discontinued item of the same name instead, keeping its old
    recipe).

    Returns:
        str | Response: The add form, or a redirect to the menu page after a
            successful insert.

    Side effects: inserts or reactivates a menu item and writes its recipe on success.
    """
    form = request.form
    error = None
    try:
        inventory = db.fetch_inventory()
    except DB_ERRORS as exc:
        inventory = []
        error = "Could not load recipe ingredients: " + db.error_message(exc)

    if request.method == "POST" and not error:
        name = form.get("name", "").strip()
        category = form.get("category")
        try:
            price = float(form.get("price", ""))
        except ValueError:
            price = None
        if not name or len(name) > 150:
            error = "Enter a menu item name of at most 150 characters."
        elif price is None:
            error = "Price must be a valid number."
        elif not math.isfinite(price) or price < 0 or price > 99999999.99:
            error = "Price must be finite and between 0 and 99,999,999.99."
        elif category not in MENU_CATEGORIES:
            error = "Choose a category."
        else:
            try:
                ingredients = parse_recipe(form, inventory)
                _, reactivated = db.insert_menu_item(name, category, price, ingredients)
                verb = "reactivated on" if reactivated else "added to"
                flash(f'"{name}" was {verb} the menu.', "success")
                return redirect(url_for(".menu_page"))
            except DB_ERRORS as exc:
                error = "Could not add menu item: " + db.error_message(exc)
    return render_template(
        "staff/manager/add_menu_item.html",
        page="Menu",
        form=form,
        error=error,
        inventory=inventory,
        categories=MENU_CATEGORIES,
    )


# ---------------------------------------------------------------------------
# Manager: order history and reports
# ---------------------------------------------------------------------------


@bp.route("/manager/orders")
@manager_required
def orders_page():
    """Render order history for the current restaurant date.

    Returns:
        str: Rendered order history page with the shared payment-method labels for
            web orders; a database error leaves the table empty with a flash.
    """
    try:
        orders = db.fetch_today_orders()
    except DB_ERRORS as exc:
        flash("Error loading order history: " + db.error_message(exc), "error")
        orders = None
    return render_template(
        "staff/manager/orders.html",
        page="Order History",
        orders=orders,
        payment_labels=customer_db.PAYMENT_METHODS,
    )


@bp.route("/manager/orders/<int:order_id>.json")
@manager_required
def order_items(order_id):
    """Return the selected order ticket details for the manager dialog.

    Args:
        order_id (int): ID of the order to describe.

    Returns:
        Response: JSON ``{"items": [...]}`` with line names, quantities, and meal
            selections, or ``{"error": ...}`` with HTTP 500 on a database failure.
    """
    try:
        return jsonify(items=db.fetch_order_items(order_id))
    except DB_ERRORS as exc:
        return jsonify(error=db.error_message(exc)), 500


def parse_dt(text, default, fmt="%Y-%m-%dT%H:%M"):
    """Parse a report date or return its supplied default.

    Args:
        text (str | None): Raw query-string value.
        default: Value returned when parsing fails.
        fmt (str): ``strptime`` format expected for ``text``.

    Returns:
        datetime: The parsed timestamp, or ``default`` when ``text`` is missing or
            malformed (never raises).
    """
    try:
        return datetime.strptime(text, fmt)
    except (TypeError, ValueError):
        return default


def run_range_report(prefix, fn):
    """Reads <prefix>_from/<prefix>_to (default: 6 days ago 00:00 through today 23:59).

    Runs the given report function over the parsed datetime window and packages the
    outcome for the template without raising.

    Args:
        prefix (str): Query-parameter prefix (``"sales"`` or ``"usage"``).
        fn (Callable): Report function taking ``(start, end_exclusive)`` datetimes.

    Returns:
        dict: ``from``/``to`` echo strings, ``rows`` from the report, and ``error``
            (``None`` on success, otherwise a message for reversed ranges or query
            failures).
    """
    day = today()
    start = parse_dt(
        request.args.get(f"{prefix}_from"),
        datetime.combine(day - timedelta(days=6), datetime.min.time()),
    )
    end = parse_dt(
        request.args.get(f"{prefix}_to"),
        datetime.combine(day, datetime.min.time()).replace(hour=23, minute=59),
    )
    result = {
        "from": start.strftime("%Y-%m-%dT%H:%M"),
        "to": end.strftime("%Y-%m-%dT%H:%M"),
        "rows": [],
        "error": None,
    }
    if start > end:
        result["error"] = "Start must be on or before end"
        return result
    try:
        result["rows"] = fn(start, end + timedelta(minutes=1))
    except DB_ERRORS as exc:
        result["error"] = "Query failed: " + db.error_message(exc)
    return result


def run_margin_report():
    """Daily Sales & Profit Margin: whole days, default the last 7 days.

    Reads the ``margin_from``/``margin_to`` date parameters and runs the report
    without raising.

    Returns:
        dict: ``from``/``to`` ISO dates, ``rows`` from ``db.profit_margin_report``,
            and ``error`` (``None`` on success, otherwise a message for reversed
            ranges or query failures).
    """
    day = today()
    start = parse_dt(
        request.args.get("margin_from"), day - timedelta(days=6), "%Y-%m-%d"
    )
    end = parse_dt(request.args.get("margin_to"), day, "%Y-%m-%d")
    start = start.date() if isinstance(start, datetime) else start
    end = end.date() if isinstance(end, datetime) else end
    result = {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "rows": [],
        "error": None,
    }
    if start > end:
        result["error"] = "Start must be on or before end"
        return result
    try:
        result["rows"] = db.profit_margin_report(start, end)
    except DB_ERRORS as exc:
        result["error"] = "Query failed: " + db.error_message(exc)
    return result


def xreport_svg(sales):
    """Hourly sales line chart (port of XReportGraph), as inline SVG.

    Args:
        sales (list[float]): Revenue totals for hours 0–23.

    Returns:
        Markup: A safe inline SVG line chart with a dollar-scaled y-axis (rounded up
            to the next hundred, minimum $100), per-hour data points with tooltips,
            and AM/PM hour labels.
    """
    w, h, left, right, top, bottom = 560, 280, 60, 20, 20, 50
    gw, gh = w - left - right, h - top - bottom
    peak = max(100.0, math.ceil(max(sales) / 100.0) * 100)

    def x(hr):
        """Convert a sales hour into an SVG horizontal coordinate.

        Args:
            hr (int): Hour of day, 0–23.

        Returns:
            float: X pixel position within the chart's grid.
        """
        return left + hr * gw / 23

    def y(v):
        """Convert a sales value into an SVG vertical coordinate.

        Args:
            v (float): Revenue amount to plot.

        Returns:
            float: Y pixel position, scaled against the chart's peak value.
        """
        return top + gh - v / peak * gh

    parts = [
        f'<svg class="xchart" viewBox="0 0 {w} {h}" role="img" aria-label="Hourly sales today">'
    ]
    for i in range(6):
        gy = top + gh - i * gh / 5
        parts.append(
            f'<line class="grid" x1="{left}" y1="{gy}" x2="{left + gw}" y2="{gy}"/>'
        )
        parts.append(
            f'<text class="ylab" x="{left - 8}" y="{gy + 4}">${peak * i / 5:,.0f}</text>'
        )
    parts.append(
        f'<line class="axis" x1="{left}" y1="{top}" x2="{left}" y2="{top + gh}"/>'
    )
    parts.append(
        f'<line class="axis" x1="{left}" y1="{top + gh}" x2="{left + gw}" y2="{top + gh}"/>'
    )
    pts = " ".join(f"{x(hr):.1f},{y(v):.1f}" for hr, v in enumerate(sales))
    parts.append(f'<polyline class="line" points="{pts}"/>')
    for hr, v in enumerate(sales):
        parts.append(
            f'<circle class="pt" cx="{x(hr):.1f}" cy="{y(v):.1f}" r="3">'
            f"<title>{hr:02d}:00 — ${v:,.2f}</title></circle>"
        )
    for hr in range(0, 24, 2):
        lab = (
            "12 AM"
            if hr == 0
            else f"{hr} AM"
            if hr < 12
            else "12 PM"
            if hr == 12
            else f"{hr - 12} PM"
        )
        parts.append(
            f'<text class="xlab" x="{x(hr):.1f}" y="{top + gh + 18}">{lab}</text>'
        )
    parts.append(
        f'<text class="xtitle" x="{left + gw / 2}" y="{h - 6}">Hour of Day</text></svg>'
    )
    return Markup("".join(parts))


@bp.route("/manager/reports")
@manager_required
def reports_page():
    """Render the requested sales, usage, restock, and profit reports.

    Combines the Java report quads (sales, usage, restock, profit margin) plus the
    X-report hourly chart; each report is computed independently so one failing query
    still renders the rest with an inline error message.

    Returns:
        str: Rendered reports page.
    """
    sales = run_range_report("sales", db.sales_report)
    margin = run_margin_report()
    usage = run_range_report("usage", db.usage_report)
    restock = {"rows": [], "error": None}
    try:
        restock["rows"] = db.restock_report()
    except DB_ERRORS as exc:
        restock["error"] = "Query failed: " + db.error_message(exc)
    xreport = {"error": None, "chart": None, "total": 0.0}
    try:
        hourly = db.hourly_sales()
        xreport["chart"], xreport["total"] = xreport_svg(hourly), sum(hourly)
    except DB_ERRORS as exc:
        xreport["error"] = "Query failed: " + db.error_message(exc)
    return render_template(
        "staff/manager/reports.html",
        page="Reports",
        sales=sales,
        margin=margin,
        usage=usage,
        restock=restock,
        xreport=xreport,
    )
