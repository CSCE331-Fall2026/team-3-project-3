"""Staff (cashier + manager) database layer.

Python port of the Java InventoryDAO, OrderHistoryDAO, and the SQL inside CashierGUI and
ReportWithFourQuads. Connects through src/customer/db.connect(), so it reads the same
.env settings (DB_URL / DB_USER / DB_PASSWORD or DATABASE_URL).
"""

from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid5

import psycopg
from flask import current_app, g

from ..customer import db as customer_db
from ..customer import rewards

THRESHOLD_COL = "Minimum_Threshold"


class DBError(Exception):
    """A business-rule failure with a message that is safe to show staff.

    Raised for validation problems (duplicate names, insufficient stock, inactive
    items) rather than connectivity issues; ``error_message`` passes the text through
    to the page unchanged.
    """


class DBUnavailable(Exception):
    """The database could not be reached or is not configured.

    Views registered against this exception render a generic 503 page instead of
    exposing connection details.
    """


# ---------------------------------------------------------------------------
# Connection handling: one connection per request, autocommit unless in transaction()
# ---------------------------------------------------------------------------


def get_conn():
    """Reuse or open the request-scoped staff database connection.

    The connection is created lazily through ``customer_db.connect()`` (looked up at
    call time so tests can patch it), switched to autocommit mode, and cached on
    Flask's ``g`` so every staff query in the request shares it.

    Returns:
        psycopg.Connection: The request-scoped connection in autocommit mode.

    Raises:
        DBUnavailable: If the database is unreachable or not configured; the original
            error is logged by exception type only, never shown to staff.
    """
    if "staff_db" not in g:
        try:
            conn = customer_db.connect()  # looked up at call time so tests can patch it
            conn.autocommit = True
        except (psycopg.OperationalError, RuntimeError) as exc:
            current_app.logger.error(
                "Staff database connection failed: %s", type(exc).__name__
            )
            raise DBUnavailable() from exc
        g.staff_db = conn
    return g.staff_db


def close_conn(_exc=None):
    """Close and remove the request-scoped staff database connection.

    Registered as a Flask teardown callback; silently does nothing when no connection
    was opened during the request.

    Args:
        _exc: Optional exception passed by Flask's teardown hook; ignored.
    """
    conn = g.pop("staff_db", None)
    if conn is not None:
        conn.close()


def _clean(row):
    """Convert decimal row values to numbers usable by the staff interface.

    Args:
        row (dict): One result row keyed by column alias.

    Returns:
        dict: A new mapping with every ``Decimal`` value replaced by a ``float``;
            other values pass through unchanged.
    """
    return {k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()}


def query(sql, params=()):
    """Execute a parameterized query and return normalized result rows.

    Args:
        sql (str): SQL statement using ``%s`` placeholders.
        params (tuple): Values bound to the statement's placeholders.

    Returns:
        list[dict]: All result rows, each passed through ``_clean``.
    """
    return [_clean(r) for r in get_conn().execute(sql, params).fetchall()]


def query_one(sql, params=()):
    """Return the first normalized query result or None.

    Args:
        sql (str): SQL statement using ``%s`` placeholders.
        params (tuple): Values bound to the statement's placeholders.

    Returns:
        dict | None: The first cleaned row, or ``None`` when the query matched
            nothing.
    """
    rows = query(sql, params)
    return rows[0] if rows else None


@contextmanager
def transaction():
    """Yield the connection inside one transaction; commits, or rolls back on error.

    Side effects: suspends the connection's autocommit behavior for the block, commits
    all statements in the block on success, and rolls them back if the block raises.

    Yields:
        psycopg.Connection: The request-scoped connection operating transactionally.
    """
    conn = get_conn()
    with conn.transaction():
        yield conn


def error_message(exc):
    """Build user-facing text for a database error, without connection details.

    Args:
        exc (Exception): The caught database or business-rule error.

    Returns:
        str: The ``DBError`` message as-is, a generic retry notice for connection
            failures, or the PostgreSQL primary diagnostic message (falling back to
            ``str(exc)``) for other errors.
    """
    if isinstance(exc, DBError):
        return str(exc)
    if isinstance(exc, psycopg.OperationalError):
        return "The database is unavailable. Please try again shortly."
    diag = getattr(exc, "diag", None)
    return (diag.message_primary if diag and diag.message_primary else None) or str(exc)


# ---------------------------------------------------------------------------
# Inventory (InventoryDAO)
# ---------------------------------------------------------------------------

_INV_COLS = (
    f"InventoryID AS id, ItemName AS name, Unit AS unit, {THRESHOLD_COL} AS threshold, "
    "Quantity AS quantity, ShelfLifeDays AS shelf_life_days"
)


def fetch_inventory(active=True):
    """Active (or discontinued) inventory items, ordered by name.

    Args:
        active (bool): ``True`` for active items, ``False`` for discontinued ones.

    Returns:
        list[dict]: Item rows (``id``, ``name``, ``unit``, ``threshold``,
            ``quantity``, ``shelf_life_days``) with an added ``low`` flag set when the
            quantity is at or below the minimum threshold.
    """
    rows = query(
        f"SELECT {_INV_COLS} FROM Inventory WHERE Active = %s ORDER BY ItemName",
        (active,),
    )
    for r in rows:
        r["low"] = r["quantity"] <= r["threshold"]
    return rows


def update_quantities(changes):
    """Apply manager quantity edits in one transaction.

    Args:
        changes (dict): Mapping of ``InventoryID`` to its new quantity. An empty
            mapping is a no-op with no transaction opened.

    Side effects: updates ``Inventory.Quantity`` rows; commits or rolls back as a
        unit.
    """
    if not changes:
        return
    with transaction() as conn:
        conn.cursor().executemany(
            "UPDATE Inventory SET Quantity = %s WHERE InventoryID = %s",
            [(q, i) for i, q in changes.items()],
        )


def insert_item(name, unit, threshold, quantity, shelf_life_days):
    """Adds a brand-new inventory row (ID = MAX + 1). Names are unique, even vs inactive rows.

    Args:
        name (str): Display name for the ingredient; case-insensitively unique.
        unit (str): Measurement unit (for example ``oz`` or ``each``).
        threshold (float): Minimum on-hand quantity before the item counts as low
            stock.
        quantity (float): Starting on-hand quantity.
        shelf_life_days (int): Number of days the ingredient keeps.

    Returns:
        int: The newly assigned ``InventoryID``.

    Raises:
        DBError: If an active item already uses the name, or the name belongs to a
            discontinued item (which must be reactivated instead).

    Side effects: inserts one ``Inventory`` row inside a transaction.
    """
    with transaction() as conn:
        row = conn.execute(
            "SELECT Active AS active FROM Inventory WHERE LOWER(ItemName) = LOWER(%s)",
            (name,),
        ).fetchone()
        if row:
            if row["active"]:
                raise DBError(
                    f'An active inventory item named "{name}" already exists.'
                )
            raise DBError(f'"{name}" is discontinued. Use Reactivate Item instead.')
        new_id = conn.execute(
            "SELECT COALESCE(MAX(InventoryID), 0) + 1 AS id FROM Inventory"
        ).fetchone()["id"]
        conn.execute(
            f"INSERT INTO Inventory (InventoryID, ItemName, Unit, {THRESHOLD_COL}, Quantity, "
            "ShelfLifeDays, Active) VALUES (%s, %s, %s, %s, %s, %s, TRUE)",
            (new_id, name, unit, threshold, quantity, shelf_life_days),
        )
    return new_id


def reactivate_inventory_item(inventory_id, starting_quantity):
    """Restore an inventory ingredient with a validated starting quantity.

    Args:
        inventory_id (int): ID of the discontinued item to restore.
        starting_quantity (float): On-hand quantity to set on reactivation.

    Raises:
        DBError: If no matching discontinued row exists (already active or unknown
            ID).

    Side effects: sets ``Active = TRUE`` and replaces the stored quantity in one
        transaction.
    """
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE Inventory SET Quantity = %s, Active = TRUE "
            "WHERE InventoryID = %s AND Active = FALSE",
            (starting_quantity, inventory_id),
        )
        if cur.rowcount == 0:
            raise DBError(
                "This inventory item could not be reactivated. It may already be active."
            )


def discontinue_inventory_item(inventory_id):
    """Mark an inventory ingredient inactive without deleting its history.

    Args:
        inventory_id (int): ID of the item to discontinue.

    Raises:
        DBError: If no inventory row matches the ID.

    Side effects: sets ``Active = FALSE`` on one ``Inventory`` row in a transaction;
        order and recipe history referencing the row is preserved.
    """
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE Inventory SET Active = FALSE WHERE InventoryID = %s",
            (inventory_id,),
        )
        if cur.rowcount == 0:
            raise DBError(f"No inventory item found with ID {inventory_id}")


# ---------------------------------------------------------------------------
# Menu items (InventoryDAO)
# ---------------------------------------------------------------------------


def fetch_menu_items(active=True):
    """Read menu records filtered by active status.

    Args:
        active (bool): ``True`` for active menu items, ``False`` for discontinued
            ones.

    Returns:
        list[dict]: Rows with ``id``, ``name``, ``price``, and ``category``, ordered
            by ``MenuItemID``.
    """
    return query(
        "SELECT MenuItemID AS id, MenuItemName AS name, Price AS price, Category AS category "
        "FROM MenuItem WHERE Active = %s ORDER BY MenuItemID",
        (active,),
    )


def update_prices(changes):
    """Apply manager price edits in one transaction.

    Args:
        changes (dict): Mapping of ``MenuItemID`` to its new price. An empty mapping
            is a no-op with no transaction opened.

    Side effects: updates ``MenuItem.Price`` rows; commits or rolls back as a unit.
    """
    if not changes:
        return
    with transaction() as conn:
        conn.cursor().executemany(
            "UPDATE MenuItem SET Price = %s WHERE MenuItemID = %s",
            [(p, i) for i, p in changes.items()],
        )


def valid_recipe_qty(qty):
    """Check a recipe quantity: positive, at most 9,999,999.999, at most three decimal places.

    Args:
        qty: The candidate quantity, typically a raw form string.

    Returns:
        bool: ``True`` when the value parses as a finite positive ``Decimal`` within
            the allowed range and precision, ``False`` otherwise (never raises).
    """
    try:
        d = Decimal(str(qty))
    except InvalidOperation:
        return False
    if not d.is_finite() or d <= 0 or d > Decimal("9999999.999"):
        return False
    return -d.normalize().as_tuple().exponent <= 3


def fetch_menu_recipe(menu_item_id):
    """List active ingredients and any discontinued ingredients in this recipe.

    Discontinued ingredients still appear (marked ``active=False``) when they are part
    of the current recipe so the editor can keep or remove them.

    Args:
        menu_item_id (int): ID of the menu item whose recipe is being edited.

    Returns:
        list[dict]: Ingredient rows with ``id``, ``name``, ``unit``, ``active``, and
            ``qty`` (``None`` for active ingredients not yet in the recipe).
    """
    return query(
        "SELECT i.InventoryID AS id, i.ItemName AS name, i.Unit AS unit, "
        "i.Active AS active, r.QuantityRequired AS qty FROM Inventory i "
        "LEFT JOIN MenuItemInventory r ON r.InventoryID = i.InventoryID "
        "AND r.MenuItemID = %s WHERE i.Active OR r.InventoryID IS NOT NULL "
        "ORDER BY i.ItemName, i.InventoryID",
        (menu_item_id,),
    )


def write_menu_recipe(conn, menu_item_id, ingredients):
    """Write recipe rows after the caller validates the ingredients.

    Args:
        conn (psycopg.Connection): Open connection already inside a transaction.
        menu_item_id (int): Menu item receiving the recipe rows.
        ingredients (dict): Mapping of ``InventoryID`` to ``QuantityRequired``.

    Side effects: inserts one ``MenuItemInventory`` row per ingredient within the
        caller's transaction; an empty mapping inserts nothing.
    """
    if ingredients:
        conn.cursor().executemany(
            "INSERT INTO MenuItemInventory (MenuItemID, InventoryID, QuantityRequired) "
            "VALUES (%s, %s, %s)",
            [(menu_item_id, inv_id, qty) for inv_id, qty in ingredients.items()],
        )


def update_menu_item(menu_item_id, category, entree_count, ingredients):
    """Update an active item's category and replace its recipe atomically.

    Args:
        menu_item_id (int): ID of the item to update.
        category (str): New classification, one of the manager menu categories.
        entree_count (int): Number of entrees included for meal items; 0 otherwise.
        ingredients (dict): Mapping of ``InventoryID`` to ``QuantityRequired`` for
            the replacement recipe.

    Raises:
        DBError: If the item is no longer active, or a discontinued ingredient is
            being re-added with a different quantity (discontinued ingredients may
            only be kept or removed).

    Side effects: locks ``MenuItem``/``MenuItemInventory`` before inventory locks to
        match checkout's table order, then updates the row and replaces its recipe in
        one transaction.
    """
    with transaction() as conn:
        # Acquire these locks before inventory locks, matching checkout's table order.
        conn.execute("LOCK TABLE MenuItem, MenuItemInventory IN ROW EXCLUSIVE MODE")
        updated = conn.execute(
            "UPDATE MenuItem SET Category = %s, EntreeCount = %s "
            "WHERE MenuItemID = %s AND Active",
            (category, entree_count, menu_item_id),
        )
        if not updated.rowcount:
            raise DBError("This menu item is no longer active.")
        if ingredients:
            rows = conn.execute(
                "SELECT i.InventoryID AS id, i.Active AS active, r.QuantityRequired AS qty "
                "FROM Inventory i LEFT JOIN MenuItemInventory r "
                "ON r.InventoryID = i.InventoryID AND r.MenuItemID = %s "
                "WHERE i.InventoryID = ANY(%s) ORDER BY i.InventoryID FOR UPDATE OF i",
                (menu_item_id, list(ingredients)),
            ).fetchall()
            if len(rows) != len(ingredients) or any(
                not row["active"] and row["qty"] != ingredients[row["id"]]
                for row in rows
            ):
                raise DBError("Discontinued ingredients can only be kept or removed.")
        conn.execute(
            "DELETE FROM MenuItemInventory WHERE MenuItemID = %s", (menu_item_id,)
        )
        write_menu_recipe(conn, menu_item_id, ingredients)


def insert_menu_item(name, category, price, ingredients):
    """Creates a menu item and its recipe atomically.

    A discontinued item with the same name is reactivated instead, keeping its existing
    recipe. ingredients: {InventoryID: QuantityRequired}. Returns (id, reactivated).

    Args:
        name (str): Display name; case-insensitively unique among active items.
        category (str): Menu classification for the item.
        price (float): Standalone price.
        ingredients (dict): Mapping of ``InventoryID`` to ``QuantityRequired``.

    Returns:
        tuple: ``(id, reactivated)`` — the ``MenuItemID`` and ``True`` when an existing
            discontinued item was restored rather than created.

    Raises:
        DBError: If an active item already uses the name, multiple discontinued items
            share it, an ingredient quantity fails ``valid_recipe_qty``, or a selected
            ingredient is missing or discontinued.

    Side effects: inserts (or reactivates) one ``MenuItem`` row and writes its
        ``MenuItemInventory`` recipe rows inside one transaction; ingredient rows are
        locked while validated.
    """
    with transaction() as conn:
        existing = None
        for row in conn.execute(
            "SELECT MenuItemID AS id, Active AS active FROM MenuItem "
            "WHERE LOWER(MenuItemName) = LOWER(%s)",
            (name,),
        ).fetchall():
            if row["active"]:
                raise DBError(f'An active menu item named "{name}" already exists.')
            if existing is not None:
                raise DBError("Multiple discontinued items have this name.")
            existing = row["id"]
        if existing is not None:
            conn.execute(
                "UPDATE MenuItem SET Price = %s, Category = %s, Active = TRUE "
                "WHERE MenuItemID = %s",
                (price, category, existing),
            )
            return existing, True

        for inv_id, qty in ingredients.items():
            if not valid_recipe_qty(qty):
                raise DBError(
                    "Ingredient quantities must be positive with at most three "
                    "decimal places."
                )
            row = conn.execute(
                "SELECT Active AS active FROM Inventory WHERE InventoryID = %s FOR UPDATE",
                (inv_id,),
            ).fetchone()
            if not row or not row["active"]:
                raise DBError(
                    "A selected ingredient is no longer active. Reopen the form."
                )

        new_id = conn.execute(
            "SELECT COALESCE(MAX(MenuItemID), 0) + 1 AS id FROM MenuItem"
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO MenuItem (MenuItemID, MenuItemName, Category, Price, Active) "
            "VALUES (%s, %s, %s, %s, TRUE)",
            (new_id, name, category, price),
        )
        write_menu_recipe(conn, new_id, ingredients)
    return new_id, False


def discontinue_menu_item(menu_item_id):
    """Mark a menu item inactive while retaining its recipe and order history.

    Args:
        menu_item_id (int): ID of the menu item to discontinue.

    Raises:
        DBError: If no menu row matches the ID.

    Side effects: sets ``Active = FALSE`` on one ``MenuItem`` row in a transaction.
    """
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE MenuItem SET Active = FALSE WHERE MenuItemID = %s", (menu_item_id,)
        )
        if cur.rowcount == 0:
            raise DBError(f"No menu item found with ID {menu_item_id}")


# ---------------------------------------------------------------------------
# Order history (OrderHistoryDAO)
# ---------------------------------------------------------------------------


def fetch_today_orders():
    """Read orders placed on the current restaurant date.

    Returns:
        list[dict]: Order rows with ``id``, 12-hour ``time_made``, ``total``, an
            ``online`` flag (``True`` for customer web orders), and the web receipt's
            ``payment_method`` (``None`` for in-store orders), newest first.
    """
    return query(
        "SELECT o.OrderID AS id, TO_CHAR(o.OrderTime, 'HH12:MI:SS AM') AS time_made, "
        "o.Total AS total, (w.order_id IS NOT NULL) AS online, "
        "w.receipt->>'payment_method' AS payment_method "
        "FROM Orders o LEFT JOIN customer_web_order w ON w.order_id = o.OrderID "
        "WHERE o.OrderDate = CURRENT_DATE "
        "ORDER BY o.OrderTime DESC, o.OrderID DESC"
    )


def fetch_order_items(order_id):
    """Read ticket lines and selected meal components for an order.

    Args:
        order_id (int): ID of the order whose lines are being viewed.

    Returns:
        list[dict]: Line rows with ``name``, ``qty``, and ``selections`` — a
            newline-separated list of chosen meal components, ``'Selections not
            recorded'`` for legacy meal lines, or an empty string for standalone
            items.
    """
    return query(
        "SELECT m.MenuItemName AS name, oi.Qty AS qty, COALESCE((SELECT STRING_AGG("
        "s.Qty::text || 'x ' || sm.MenuItemName, CHR(10) ORDER BY sm.Category DESC, "
        "sm.MenuItemName) "
        "FROM OrderItemSelection s JOIN MenuItem sm ON sm.MenuItemID = s.MenuItemID "
        "WHERE s.OrderItemID = oi.OrderItemID), "
        "CASE WHEN m.EntreeCount > 0 THEN 'Selections not recorded' ELSE '' END) AS selections "
        "FROM OrderItem oi JOIN MenuItem m ON m.MenuItemID = oi.MenuItemID "
        "WHERE oi.OrderID = %s ORDER BY oi.OrderItemID",
        (order_id,),
    )


# ---------------------------------------------------------------------------
# Cashier (CashierGUI)
# ---------------------------------------------------------------------------


def menu_for_category(category):
    """Active menu items in a category whose recipe uses no discontinued ingredient.

    Args:
        category (str): One of the cashier categories (for example ``"Meals"``).

    Returns:
        list[dict]: Sellable items with ``id``, ``name``, ``price``, and
            ``entree_count``, ordered by ``MenuItemID``.
    """
    return query(
        "SELECT m.MenuItemID AS id, m.MenuItemName AS name, m.Price AS price, "
        "COALESCE(m.EntreeCount, 0) AS entree_count "
        "FROM MenuItem m WHERE m.Category = %s AND m.Active = TRUE "
        "AND NOT EXISTS (SELECT 1 FROM MenuItemInventory mii "
        "  JOIN Inventory i ON i.InventoryID = mii.InventoryID "
        "  WHERE mii.MenuItemID = m.MenuItemID AND i.Active = FALSE) "
        "ORDER BY m.MenuItemID",
        (category,),
    )


def active_menu_item(menu_item_id):
    """Read a menu item only when it is active.

    Args:
        menu_item_id (int): ID of the menu item to load.

    Returns:
        dict: Row with ``id``, ``name``, ``price``, ``category``, and
            ``entree_count``.

    Raises:
        DBError: If the item does not exist or is discontinued.
    """
    row = query_one(
        "SELECT MenuItemID AS id, MenuItemName AS name, Price AS price, Category AS category, "
        "COALESCE(EntreeCount, 0) AS entree_count "
        "FROM MenuItem WHERE MenuItemID = %s AND Active = TRUE",
        (menu_item_id,),
    )
    if row is None:
        raise DBError("This menu item is no longer available.")
    return row


def meal_options(category):
    """Choices for a meal slot ('Sides' or 'Entrees'), soups excluded, with standalone prices.

    Args:
        category (str): ``"Sides"`` or ``"Entrees"``.

    Returns:
        list[dict]: Active items in the category with ``id``, ``name``, and
            ``price``, ordered by name.

    Raises:
        DBError: If the category has no active items to offer.
    """
    rows = query(
        "SELECT MenuItemID AS id, MenuItemName AS name, Price AS price FROM MenuItem "
        "WHERE Category = %s AND Active = TRUE AND MenuItemName NOT LIKE '%%SOUP%%' "
        "ORDER BY MenuItemName",
        (category,),
    )
    if not rows:
        raise DBError(f"No active {category} to choose from.")
    return rows


def meal_price(base, entree_count, components, kinds, prices):
    """Unit price of a meal: the base price covers one side and the included entrees;
    extra components are charged at their standalone prices (CashierGUI.mealPrice).

    Args:
        base (float): Standalone price of the meal item.
        entree_count (int): Number of entrees the base price includes.
        components (list[int]): Menu item IDs chosen for the side/entree slots.
        kinds (dict): Mapping of component ID to its category (``"Sides"`` or
            ``"Entrees"``).
        prices (dict): Mapping of component ID to its standalone price.

    Returns:
        float: The computed unit price for the customized meal.
    """
    free_sides, free_entrees, extra = 1, entree_count, 0.0
    for comp in components:
        if kinds.get(comp) == "Sides":
            if free_sides > 0:
                free_sides -= 1
                continue
        elif free_entrees > 0:
            free_entrees -= 1
            continue
        extra += prices.get(comp, 0.0)
    return base + extra


def _components(line):
    """Return meal components or the standalone item for a ticket line.

    Args:
        line (dict): A cart line with ``menu_item_id`` and ``selections`` keys.

    Returns:
        list[int]: The base item ID followed by every selected component ID — the
            full set of menu items whose recipes the line consumes.
    """
    return [line["menu_item_id"]] + list(line["selections"])


def validate_cart(lines, conn=None):
    """Checks combined ingredient demand for the whole cart.

    Returns {InventoryID: total quantity required}. Raises DBError if an item is
    inactive, has no recipe, or stock is insufficient.

    Args:
        lines (list[dict]): Cart lines with ``menu_item_id``, ``selections``, and
            ``qty``.
        conn (psycopg.Connection, optional): Connection to read through; defaults to
            the request-scoped connection. Callers inside a transaction pass their own
            so validation sees their locked view of the data.

    Returns:
        dict: Mapping of ``InventoryID`` to the total ``Decimal`` quantity the cart
            requires.

    Raises:
        DBError: If any item is inactive, has no recipe, a required inventory row is
            missing, or stock is insufficient.
    """
    conn = conn or get_conn()
    required = {}
    for line in lines:
        for mid in _components(line):
            row = conn.execute(
                "SELECT Active AS active FROM MenuItem WHERE MenuItemID = %s", (mid,)
            ).fetchone()
            if not row or not row["active"]:
                raise DBError("A selected item is no longer active.")
            recipe = conn.execute(
                "SELECT InventoryID AS inv, QuantityRequired AS qty "
                "FROM MenuItemInventory WHERE MenuItemID = %s",
                (mid,),
            ).fetchall()
            if not recipe:
                raise DBError(
                    f"A selected item has no inventory recipe (menu item {mid})."
                )
            for r in recipe:
                required[r["inv"]] = (
                    required.get(r["inv"], Decimal(0))
                    + Decimal(str(r["qty"])) * line["qty"]
                )

    for inv_id, need in required.items():
        row = conn.execute(
            "SELECT ItemName AS name, Quantity AS qty, Active AS active "
            "FROM Inventory WHERE InventoryID = %s",
            (inv_id,),
        ).fetchone()
        if not row:
            raise DBError("A required inventory item is missing.")
        if not row["active"] or Decimal(str(row["qty"])) < need:
            raise DBError(f"Not enough {row['name']} for this order.")
    return required


def reward_terms(line):
    """Return the point cost and base-price discount for one eligible ticket line.

    Only single-quantity meals (bowl, plate, or bigger plate) with selections can
    be redeemed. The line's stored price is recomputed from current menu data so a
    stale or edited ticket cannot be redeemed at an outdated price.

    Args:
        line (dict): Cart line with ``menu_item_id``, ``qty``, ``selections``, and
            ``price``.

    Returns:
        dict: ``points`` (redemption cost of the base item) and ``discount`` (the
        base meal price covered by points; extras stay charged).

    Raises:
        DBError: If the line is not a redeemable meal, a selection was removed from
            the menu, or the meal's price changed since it was added to the ticket.
    """
    item = active_menu_item(line["menu_item_id"])
    points = rewards.redemption_cost(item["name"])
    if not points or line["qty"] != 1 or not line["selections"]:
        raise DBError("Choose one bowl, plate, or bigger plate to redeem.")
    kinds = {}
    prices = {}
    for category in ("Sides", "Entrees"):
        for option in meal_options(category):
            kinds[option["id"]] = category
            prices[option["id"]] = option["price"]
    if any(component not in kinds for component in line["selections"]):
        raise DBError("A meal selection is no longer available.")
    price = meal_price(
        item["price"], item["entree_count"], line["selections"], kinds, prices
    )
    if round(line["price"], 2) != round(price, 2):
        raise DBError("The meal price changed. Remove the meal and add it again.")
    return {"points": points, "discount": item["price"]}


def reward_customer(email):
    """Resolve a unique email to a rewards account ID.

    The match is case-insensitive and ignores surrounding whitespace. At most two
    rows are read, just enough to detect an ambiguous match.

    Args:
        email (str): Customer email as entered by the cashier.

    Returns:
        int: The matching ``customer_id``.

    Raises:
        DBError: If the email matches zero accounts or more than one.
    """
    customers = query(
        "SELECT customer_id FROM customer WHERE lower(trim(email)) = lower(%s) LIMIT 2",
        (email,),
    )
    if len(customers) != 1:
        raise DBError("That email does not identify a single rewards account.")
    return customers[0]["customer_id"]


def check_reward_balance(customer_id, points):
    """Check that the attached account can cover the selected reward.

    This is the apply-time check shown to the cashier; the authoritative spend
    happens again inside the checkout transaction via ``rewards.spend``.

    Args:
        customer_id (int): Attached rewards account.
        points (int): Point cost of the selected meal.

    Raises:
        DBError: If the account no longer exists or its balance is below
            ``points``; the message states both amounts.
    """
    balance = rewards.balance(get_conn(), customer_id)
    if balance is None:
        raise DBError("The attached rewards account no longer exists.")
    if balance < points:
        raise DBError(
            f"This meal requires {points:,} points. The account has {balance:,}."
        )


def ticket_item_names(lines):
    """Look up the names of all ticket items and meal selections.

    Args:
        lines (list[dict]): Cart lines with ``menu_item_id`` and ``selections``.

    Returns:
        dict: Mapping of menu item ID to name for every item referenced by the
        ticket; empty when the ticket has no lines.
    """
    ids = sorted({item_id for line in lines for item_id in _components(line)})
    if not ids:
        return {}
    return {
        row["id"]: row["name"]
        for row in query(
            "SELECT MenuItemID AS id, MenuItemName AS name FROM MenuItem WHERE MenuItemID = ANY(%s)",
            (ids,),
        )
    }


def cashier_receipt(order_id, lines, total, subtotal, redemption, reward):
    """Capture the items, paid totals, and rewards as shown in Previous orders.

    Builds the same receipt shape the customer app stores for web orders, marked
    with ``source: "cashier"`` so the history page can tell them apart. Redeemed
    lines carry the discounted price plus ``redeemed``/``points_cost`` markers.

    Args:
        order_id (int): The newly assigned ``OrderID``.
        lines (list[dict]): Ticket lines with ``key``, ``menu_item_id``, ``qty``,
            ``selections``, and ``price``.
        total (float): Final charged total including tax.
        subtotal (float): Paid pre-tax subtotal after any reward discount.
        redemption (dict | None): Applied reward with ``key``, ``points``, and
            ``discount``, or ``None``.
        reward (dict): Rewards summary (for example points earned) to embed under
            ``rewards``.

    Returns:
        dict: The receipt document stored in ``customer_web_order``.
    """
    names = ticket_item_names(lines)
    receipt_lines = []
    for line in lines:
        redeemed = bool(redemption and line["key"] == redemption["key"])
        price = customer_db.money(line["price"])
        if redeemed:
            price -= customer_db.money(redemption["discount"])
        item = {
            "id": line["menu_item_id"],
            "name": names[line["menu_item_id"]],
            "quantity": line["qty"],
            "selections": line["selections"],
            "choice_names": [names[item] for item in line["selections"]],
            "unit_price": str(price),
            "line_total": str(price * line["qty"]),
        }
        if redeemed:
            item.update(redeemed=True, points_cost=redemption["points"])
        receipt_lines.append(item)
    total = customer_db.money(total)
    subtotal = customer_db.money(subtotal)
    receipt = {
        "order_id": order_id,
        "source": "cashier",
        "lines": receipt_lines,
        "subtotal": str(subtotal),
        "tax": str(total - subtotal),
        "total": str(total),
        "rewards": dict(reward),
    }
    if redemption:
        receipt["points_redeemed"] = redemption["points"]
        receipt["rewards"]["points_redeemed"] = redemption["points"]
    return receipt


def checkout(
    lines, total, redemption=None, *, customer_id=None, subtotal=0, browser_key=None
):
    """Writes the order in one transaction: Orders, OrderItem, OrderItemSelection, and
    inventory decrements. Lock order matches the Java cashier and the customer app so
    their MAX+1 IDs cannot collide.

    Args:
        lines (list[dict]): Cart lines with ``menu_item_id``, ``selections``, and
            ``qty``.
        total (float): Final order total including tax, as computed by the caller.
        redemption (dict | None): Selected line, account, point cost, and discount.
        customer_id (int | None): Attached rewards account.
        subtotal (float): Paid pre-tax subtotal used to calculate points earned.
        browser_key (str | None): Browser ID used to identify retries of linked tickets.

    Returns:
        tuple: The newly assigned ``OrderID`` and the points earned.

    Raises:
        DBError: If cart validation fails, inventory changed concurrently, the
            reward no longer matches the ticket, the account cannot cover the
            points, or the ticket was already checked out under a different
            account; the whole order rolls back.

    Side effects: inserts the order, its ticket lines, and meal-selection rows;
        decrements ``Inventory.Quantity`` for every consumed ingredient; spends
        the redemption's points and awards points on the paid subtotal when an
        account is attached; stores a receipt row in ``customer_web_order`` so the
        ticket appears in the customer's Previous orders. Retried submissions of
        the same ticket (identified by a ``uuid5`` of ``browser_key`` and the
        line keys) return the original order instead of double-charging. All of
        this happens inside a single transaction.
    """
    with transaction() as conn:
        conn.execute("LOCK TABLE MenuItem, MenuItemInventory IN SHARE MODE")
        conn.execute("LOCK TABLE Inventory IN SHARE ROW EXCLUSIVE MODE")
        conn.execute("LOCK TABLE Orders, OrderItem IN EXCLUSIVE MODE")
        if customer_id is not None:
            # Ticket line keys are unique within the browser and survive POST retries.
            line_keys = ",".join(str(line["key"]) for line in lines)
            checkout_key = uuid5(UUID(browser_key), f"cashier:{line_keys}")
            previous = conn.execute(
                """SELECT order_id, customer_id, points_earned FROM customer_web_order
                WHERE checkout_key = %s""",
                (checkout_key,),
            ).fetchone()
            if previous:
                if previous["customer_id"] != customer_id:
                    raise DBError("This ticket was already checked out.")
                return previous["order_id"], previous["points_earned"]
        required = validate_cart(lines, conn)

        if redemption:
            line = next(
                (line for line in lines if line["key"] == redemption["key"]), None
            )
            if line is None:
                raise DBError("The reward meal was removed. Apply the reward again.")
            terms = reward_terms(line)
            if any(redemption[name] != value for name, value in terms.items()):
                raise DBError("The reward changed. Apply it again before checkout.")
            if rewards.spend(conn, redemption["customer_id"], terms["points"]) is None:
                raise DBError("The account no longer has enough points for this meal.")

        ids = conn.execute(
            "SELECT (SELECT COALESCE(MAX(OrderID), 0) + 1 FROM Orders) AS oid, "
            "(SELECT COALESCE(MAX(OrderItemID), 0) FROM OrderItem) AS oiid"
        ).fetchone()
        order_id, order_item_id = ids["oid"], ids["oiid"]

        conn.execute(
            "INSERT INTO Orders (OrderID, OrderDate, OrderTime, Total) "
            "VALUES (%s, CURRENT_DATE, CURRENT_TIME, %s)",
            (order_id, total),
        )

        for line in lines:
            order_item_id += 1
            conn.execute(
                "INSERT INTO OrderItem (OrderItemID, OrderID, MenuItemID, Qty) "
                "VALUES (%s, %s, %s, %s)",
                (order_item_id, order_id, line["menu_item_id"], line["qty"]),
            )
            counts = {}
            for comp in line["selections"]:
                counts[comp] = counts.get(comp, 0) + 1
            for comp, n in counts.items():
                conn.execute(
                    "INSERT INTO OrderItemSelection (OrderItemID, MenuItemID, Qty) "
                    "VALUES (%s, %s, %s)",
                    (order_item_id, comp, n),
                )

        for inv_id, need in sorted(required.items()):
            cur = conn.execute(
                "UPDATE Inventory SET Quantity = Quantity - %s "
                "WHERE InventoryID = %s AND Active = TRUE AND Quantity >= %s",
                (need, inv_id, need),
            )
            if cur.rowcount != 1:
                raise DBError("Inventory changed; this order cannot be completed.")
        points_earned = 0
        if customer_id is not None:
            try:
                result = rewards.award(conn, customer_id, customer_db.money(subtotal))
            except RuntimeError as exc:
                raise DBError(str(exc)) from exc
            points_earned = result["points_earned"]
            receipt = cashier_receipt(order_id, lines, total, subtotal, redemption, result)
            customer_db.save_order_receipt(
                conn, customer_id, checkout_key, browser_key, receipt, points_earned
            )
    return order_id, points_earned


# ---------------------------------------------------------------------------
# Reports (ReportWithFourQuads)
# ---------------------------------------------------------------------------

# Every order line plus its meal selections; selections are portions with no extra revenue.
_ORDER_PORTIONS = (
    "(SELECT OrderID, MenuItemID, Qty, Qty AS PaidQty FROM OrderItem "
    "UNION ALL SELECT parent.OrderID, s.MenuItemID, parent.Qty * s.Qty, 0 "
    "FROM OrderItemSelection s JOIN OrderItem parent ON parent.OrderItemID = s.OrderItemID) oi"
)


def sales_report(start, end_exclusive):
    """Qty sold, revenue, and estimated profit per menu item. Profit uses recipe cost
    (QuantityRequired * Inventory.UnitCost); needs migrations/001_inventory_unit_costs.sql.

    Args:
        start (datetime): Inclusive start of the reporting window.
        end_exclusive (datetime): Exclusive end of the reporting window.

    Returns:
        list[dict]: Per-item rows with ``name``, ``qty``, ``revenue``, ``est_cost``,
            plus computed ``profit`` and ``margin`` (percent, or ``None`` when revenue
            is zero), ordered by revenue descending. Meal selections count toward
            quantity but add no revenue.
    """
    rows = query(
        "SELECT m.MenuItemName AS name, SUM(oi.Qty) AS qty, SUM(oi.PaidQty * m.Price) AS revenue, "
        "  SUM(oi.Qty) * COALESCE((SELECT SUM(mii.QuantityRequired * i.UnitCost) "
        "    FROM MenuItemInventory mii JOIN Inventory i ON i.InventoryID = mii.InventoryID "
        "    WHERE mii.MenuItemID = m.MenuItemID), 0) AS est_cost "
        f"FROM Orders o JOIN {_ORDER_PORTIONS} ON oi.OrderID = o.OrderID "
        "JOIN MenuItem m ON m.MenuItemID = oi.MenuItemID "
        "WHERE (o.OrderDate + o.OrderTime) >= %s AND (o.OrderDate + o.OrderTime) < %s "
        "GROUP BY m.MenuItemID, m.MenuItemName ORDER BY revenue DESC",
        (start, end_exclusive),
    )
    for r in rows:
        r["profit"] = r["revenue"] - r["est_cost"]
        r["margin"] = 100.0 * r["profit"] / r["revenue"] if r["revenue"] > 0 else None
    return rows


def profit_margin_report(start_day, end_day):
    """Per day: recorded revenue (Orders.Total), estimated ingredient cost, profit, margin.

    Args:
        start_day (date): First day to include.
        end_day (date): Last day to include.

    Returns:
        list[dict]: One row per day with ``day``, ``revenue``, ``cost``, plus computed
            ``profit`` and ``margin`` (percent, or ``None`` when revenue is zero),
            ordered by day. Days without orders are omitted.
    """
    days = {}
    for r in query(
        "SELECT OrderDate AS day, SUM(Total) AS revenue FROM Orders "
        "WHERE OrderDate >= %s AND OrderDate <= %s GROUP BY OrderDate",
        (start_day, end_day),
    ):
        days.setdefault(r["day"], {"day": r["day"], "revenue": 0.0, "cost": 0.0})[
            "revenue"
        ] = r["revenue"]
    for r in query(
        "SELECT o.OrderDate AS day, SUM(oi.Qty * mii.QuantityRequired * i.UnitCost) AS cost "
        f"FROM Orders o JOIN {_ORDER_PORTIONS} ON oi.OrderID = o.OrderID "
        "JOIN MenuItemInventory mii ON mii.MenuItemID = oi.MenuItemID "
        "JOIN Inventory i ON i.InventoryID = mii.InventoryID "
        "WHERE o.OrderDate >= %s AND o.OrderDate <= %s GROUP BY o.OrderDate",
        (start_day, end_day),
    ):
        days.setdefault(r["day"], {"day": r["day"], "revenue": 0.0, "cost": 0.0})[
            "cost"
        ] = r["cost"] or 0.0
    rows = [days[d] for d in sorted(days)]
    for r in rows:
        r["profit"] = r["revenue"] - r["cost"]
        r["margin"] = 100.0 * r["profit"] / r["revenue"] if r["revenue"] > 0 else None
    return rows


def usage_report(start, end_exclusive):
    """Ingredient usage including meal recipes and selected food.

    Args:
        start (datetime): Inclusive start of the reporting window.
        end_exclusive (datetime): Exclusive end of the reporting window.

    Returns:
        list[dict]: Rows with ingredient ``name``, ``unit``, and total ``used``
            quantity, ordered by usage descending.
    """
    return query(
        "SELECT i.ItemName AS name, i.Unit AS unit, SUM(oi.Qty * mii.QuantityRequired) AS used "
        f"FROM Orders o JOIN {_ORDER_PORTIONS} ON oi.OrderID = o.OrderID "
        "JOIN MenuItemInventory mii ON mii.MenuItemID = oi.MenuItemID "
        "JOIN Inventory i ON i.InventoryID = mii.InventoryID "
        "WHERE (o.OrderDate + o.OrderTime) >= %s AND (o.OrderDate + o.OrderTime) < %s "
        "GROUP BY i.InventoryID, i.ItemName, i.Unit ORDER BY used DESC",
        (start, end_exclusive),
    )


def restock_report():
    """Active items at or below their minimum threshold.

    Returns:
        list[dict]: Rows with ``name``, ``quantity``, ``threshold``, and ``unit``,
            ordered by how far each item is below its threshold (worst first).
    """
    return query(
        f"SELECT ItemName AS name, Quantity AS quantity, {THRESHOLD_COL} AS threshold, "
        f"Unit AS unit FROM Inventory WHERE Active = TRUE AND Quantity <= {THRESHOLD_COL} "
        f"ORDER BY ({THRESHOLD_COL} - Quantity) DESC"
    )


def hourly_sales():
    """Today's 24 totals indexed by hour of day, for the X-report.

    Returns:
        list[float]: Order revenue totals for hours 0–23 on the current date; hours
            without orders are ``0.0``.
    """
    sales = [0.0] * 24
    for r in query(
        "SELECT EXTRACT(HOUR FROM OrderTime)::int AS hour, SUM(Total) AS total "
        "FROM Orders WHERE OrderDate = CURRENT_DATE GROUP BY 1 ORDER BY 1"
    ):
        if 0 <= r["hour"] < 24:
            sales[r["hour"]] = r["total"] or 0.0
    return sales


def reactivate_menu_item(menu_item_id):
    """Restore a discontinued menu item while preserving its recipe.

    Args:
        menu_item_id (int): ID of the discontinued item to restore.

    Raises:
        DBError: If no matching discontinued row exists (already active or unknown
            ID).

    Side effects: sets ``Active = TRUE`` on one ``MenuItem`` row in a transaction.
    """
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE MenuItem SET Active = TRUE "
            "WHERE MenuItemID = %s AND Active = FALSE",
            (menu_item_id,),
        )
        if cur.rowcount == 0:
            raise DBError(
                "This menu item could not be reactivated. It may already be active."
            )
