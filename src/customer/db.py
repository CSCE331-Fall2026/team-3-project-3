"""Read the existing POS schema and submit orders atomically.

Data-access layer for the customer ordering site: connection setup, menu reads
with availability and nutrition, cart validation, and order checkout that
shares tables and locking conventions with the Java cashier application.
"""

import os
import re
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import rewards

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "pandaimages"
TAX_RATE = Decimal("0.0825")


class OrderError(ValueError):
    """A cart can no longer be fulfilled.

    Raised for invalid request shapes, unavailable items, insufficient stock or
    points, and stale totals; the customer blueprint maps it to a 409 response.
    """


# How a customer says they will pay at the counter. Nothing is charged online.
PAYMENT_METHODS = {"card": "Card", "cash": "Cash", "mobile": "Mobile pay"}


def connect():
    """Open the configured PostgreSQL connection and set the restaurant timezone.

    Reads DATABASE_URL, or DB_URL with optional DB_USER/DB_PASSWORD overrides;
    a "jdbc:" URL prefix is stripped so Java-style configuration works. Rows
    come back as dicts and the session timezone is set to timezone_name().

    Returns:
        psycopg.Connection: The open connection.

    Raises:
        RuntimeError: If no database URL is configured or it is a placeholder.
    """
    standard_url = os.environ.get("DATABASE_URL")
    url = standard_url or os.environ.get("DB_URL", "")
    if not url or "<" in url:
        raise RuntimeError("Database connection is not configured.")
    if url.startswith("jdbc:"):
        url = url[5:]
    options = {"connect_timeout": 10, "row_factory": dict_row}
    if not standard_url and os.environ.get("DB_USER"):
        options["user"] = os.environ["DB_USER"]
    if not standard_url and os.environ.get("DB_PASSWORD"):
        options["password"] = os.environ["DB_PASSWORD"]
    conn = psycopg.connect(url, **options)
    # Store order dates/times in restaurant time, like the Java JDBC driver does
    # (it sends the laptop's timezone); the database default on Neon is UTC.
    conn.execute("SELECT set_config('TimeZone', %s, false)", (timezone_name(),))
    conn.commit()
    return conn


def timezone_name():
    """Return the configured restaurant timezone or its Chicago default.

    Returns:
        str: The POS_TIMEZONE value, or "America/Chicago" when unset.
    """
    return os.environ.get("POS_TIMEZONE", "America/Chicago")


def image_name(name):
    """Only reuse photos for the same food or drink, never a different flavor.

    Matches the menu name against image file stems, falling back through
    size/kids/cub-meal suffix stripping, a few known aliases, and diet/zero
    variants so closely related items can share a photo.

    Args:
        name (str): Menu item display name; matched case-insensitively.

    Returns:
        str | None: Image filename from the pandaimages directory, or None when
        no photo matches.
    """
    images = {
        p.stem.upper(): p.name
        for p in IMAGES.iterdir()
        if p.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg", ".avif")
    }
    name = name.upper().strip()
    if name in images:
        return images[name]
    base = re.sub(r" - (KIDS|SMALL|MEDIUM|MEDDIUM|LARGE)$", "", name)
    base = re.sub(r" - CUB MEAL(?: ENTREE)?$", "", base)
    if base == "SUPER GREENS ENTREE":
        base = "SUPER GREENS"
    if base == "HOT & SOUR SOUP - CUP":
        base = "HOT & SOUR SOUP - BOWL"
    # Share each fountain drink's size-free photo across its size options.
    base = re.sub(r" \((?:PR|TX) ONLY\)$", "", base)
    if base in images:
        return images[base]
    # Diet/light versions can share the regular drink's photo when needed.
    regular = re.sub(r"\b(?:DIET|LIGHT|LITE|ZERO SUGAR|ZERO)\b\s*", "", base).strip()
    return images.get(regular)


def menu_rows(conn):
    """Read active menu items with recipe-based availability and corrected categories.

    Args:
        conn (psycopg.Connection): Open database connection.

    Returns:
        list[dict]: One row per active menu item with id, name, price,
        category, entree_count, and an availability flag derived from the
        item's inventory recipe and current stock.
    """
    return conn.execute("""
        SELECT m.MenuItemID AS id, m.MenuItemName AS name, m.Price AS price,
               CASE WHEN m.Category = 'Drinks'
                         AND m.MenuItemName ~* '\\m(STEAK|STEAMED)\\M'
                    THEN 'Entrees' ELSE m.Category END AS category,
               COALESCE(m.EntreeCount, 0) AS entree_count,
               (EXISTS (SELECT 1 FROM MenuItemInventory r WHERE r.MenuItemID=m.MenuItemID)
                AND NOT EXISTS (
                    SELECT 1 FROM MenuItemInventory r
                    LEFT JOIN Inventory i ON i.InventoryID=r.InventoryID
                    WHERE r.MenuItemID=m.MenuItemID AND
                      (i.InventoryID IS NULL OR NOT i.Active OR i.Quantity < r.QuantityRequired)
                )) AS available
        FROM MenuItem m WHERE m.Active=TRUE ORDER BY m.MenuItemID
    """).fetchall()


def read_menu():
    """Attach prices, photos, rewards, and available nutrition to the current menu.

    Nutrition rows are read only when the nutritional_value table exists, so
    older deployments without it still serve the menu.

    Returns:
        list[dict]: Menu rows with the price formatted to cents, a matching
        image filename, the point redemption cost, and a nutrition dict (or
        None) per item.
    """
    with connect() as conn:
        rows = menu_rows(conn)
        nutrition = {}
        relation = conn.execute(
            "SELECT to_regclass('nutritional_value') AS relation"
        ).fetchone()
        if relation["relation"]:
            nutrition = {
                row.pop("menuitemid"): row
                for row in conn.execute("""
                    SELECT n.menuitemid, n.portion_oz, n.calories, n.calories_from_fat,
                           n.total_fat_g, n.saturated_fat_g, n.trans_fat_g,
                           n.cholesterol_mg, n.sodium_mg, n.total_carbs_g,
                           n.dietary_fiber_g, n.dietary_fiber_is_less_than_1,
                           n.sugars_g, n.protein_g, n.is_eggs, n.is_fish,
                           n.is_milk, n.is_peanuts, n.is_sesame, n.is_shellfish,
                           n.is_soybeans, n.is_tree_nuts, n.is_wheat
                    FROM Nutritional_value n JOIN MenuItem m USING (menuitemid)
                    WHERE m.Active
                """)
            }
    for row in rows:
        row["price"] = str(money(row["price"]))
        row["image"] = image_name(row["name"])
        row["redeem_points"] = rewards.redemption_cost(row["name"])
        row["nutrition"] = nutrition.get(row["id"])
    return rows


def money(value):
    """Round a monetary value to cents.

    Args:
        value (int | float | str | Decimal): Amount to normalize.

    Returns:
        Decimal: The value quantized to two decimal places, rounding half-up.
    """
    return Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def validate_cart(conn, cart):
    """Validate menu selections, quantities, prices, and inventory for the cart.

    Rebuilds every line from server-side menu data (client prices are ignored),
    enforces meal-composition rules, charges extra portions beyond the included
    side/entree counts, applies point redemption to eligible meals, and checks
    the total stock needed across all lines. Performs reads only.

    Args:
        conn (psycopg.Connection): Open database connection.
        cart (list): Client order lines with id, quantity, selections, and an
            optional redeem flag.

    Returns:
        tuple: (receipt, required) where receipt is the displayable order
        summary (lines, subtotal, tax, total, optional points_redeemed) and
        required maps InventoryID to the Decimal quantity the order consumes.

    Raises:
        OrderError: If any line, choice, quantity, or stock level is invalid.
    """
    if not isinstance(cart, list) or not 1 <= len(cart) <= 50:
        raise OrderError("Choose between 1 and 50 order lines.")
    menu = {row["id"]: row for row in menu_rows(conn)}
    required = defaultdict(Decimal)
    lines = []
    subtotal = Decimal(0)
    points_redeemed = 0
    for line in cart:
        if not isinstance(line, dict):
            raise OrderError("Invalid order line.")
        item_id, qty = line.get("id"), line.get("quantity")
        choices = line.get("selections", [])
        redeem = line.get("redeem", False)
        if type(item_id) is not int or type(qty) is not int or not 1 <= qty <= 20:
            raise OrderError("Item quantities must be between 1 and 20.")
        if type(redeem) is not bool:
            raise OrderError("Invalid order line.")
        if not isinstance(choices, list) or any(type(i) is not int for i in choices):
            raise OrderError("Invalid meal choices.")
        item = menu.get(item_id)
        if not item or not item["available"]:
            raise OrderError("An item is no longer available. Please refresh the menu.")
        count = item["entree_count"]
        if (not count and choices) or (count and not 2 <= len(choices) <= 50):
            raise OrderError("Meals need one side and one entree, with at most 50 components.")
        included = {"Sides": 1, "Entrees": count}
        selected_counts = {"Sides": 0, "Entrees": 0}
        extras = Decimal(0)
        for selected in choices:
            option = menu.get(selected)
            if (not option or not option["available"]
                or option["category"] not in included
                or "SOUP" in option["name"].upper() or option["entree_count"]):
                raise OrderError("One of your meal choices is unavailable.")
            category = option["category"]
            selected_counts[category] += 1
            if selected_counts[category] > included[category]:
                extras += money(option["price"])
        if count and not all(selected_counts.values()):
            raise OrderError("Meals need at least one side and one entree.")
        for component in [item_id, *choices]:
            recipes = conn.execute(
                """SELECT InventoryID AS id, QuantityRequired AS quantity
                FROM MenuItemInventory WHERE MenuItemID=%s""",
                (component,),
            ).fetchall()
            if not recipes:
                raise OrderError("An item is missing its inventory recipe.")
            for recipe in recipes:
                required[recipe["id"]] += Decimal(str(recipe["quantity"])) * qty
        price = money(item["price"]) + extras
        entry = {
            "id": item_id,
            "name": item["name"],
            "quantity": qty,
            "selections": choices,
            "choice_names": [menu[i]["name"] for i in choices],
        }
        if redeem:
            # Points cover the base meal; extra portions are charged separately.
            cost = rewards.redemption_cost(item["name"])
            if cost is None:
                raise OrderError(
                    "Only bowls, plates, and bigger plates can be redeemed with points."
                )
            points_redeemed += cost * qty
            price = extras
            entry.update(redeemed=True, points_cost=cost * qty)
        subtotal += price * qty
        entry.update(unit_price=str(money(price)), line_total=str(money(price * qty)))
        lines.append(entry)
    for inventory_id, needed in required.items():
        stock = conn.execute(
            """SELECT ItemName AS name, Quantity AS quantity, Active AS active
            FROM Inventory WHERE InventoryID=%s""",
            (inventory_id,),
        ).fetchone()
        if not stock or not stock["active"] or Decimal(str(stock["quantity"])) < needed:
            raise OrderError(
                "There is not enough stock for this order. Please reduce quantities or choose another item."
            )
    tax = money(subtotal * TAX_RATE)
    receipt = {
        "lines": lines,
        "subtotal": str(money(subtotal)),
        "tax": str(tax),
        "total": str(money(subtotal + tax)),
    }
    if points_redeemed:
        receipt["points_redeemed"] = points_redeemed
    return receipt, required


def check_redemption(conn, receipt, customer_id):
    """Require a signed-in customer with enough points for the cart's redeemed meals.

    Args:
        conn (psycopg.Connection): Open database connection.
        receipt (dict): Receipt from validate_cart; no-op unless it contains
            "points_redeemed".
        customer_id (int | None): Signed-in customer ID from the session.

    Raises:
        OrderError: If redemption is requested without sign-in or with an
            insufficient point balance.
    """
    needed = receipt.get("points_redeemed", 0)
    if not needed:
        return
    if not customer_id:
        raise OrderError("Log in to redeem your points for a free meal.")
    points = rewards.balance(conn, customer_id)
    if points is None or points < needed:
        raise OrderError(
            f"Redeeming this order needs {needed:,} points. You have {points or 0:,}."
        )


def checkout(
    cart, customer_id, checkout_key, browser_key, expected_total, payment_method=None
):
    """Store an order and deduct its inventory within a transaction.

    payment_method is the customer's choice from PAYMENT_METHODS. It is recorded on
    the receipt for the counter (no payment is processed) and ignored for $0.00 orders.

    Locking and MAX+1 ID allocation mirror the Java cashier so both apps can
    write safely. A repeated checkout_key replays the stored receipt for the
    same browser instead of double-ordering; a different browser with the same
    key is rejected. Point redemption is spent and point earnings awarded
    inside the same transaction, so a failed order leaves balances untouched.

    Args:
        cart (list): Client order lines; see validate_cart.
        customer_id (int | None): Signed-in customer ID, or None for guests.
        checkout_key (UUID): Idempotency key generated per checkout attempt.
        browser_key (UUID): Per-browser identity from the session.
        expected_total (str): Total the client displayed; a mismatch aborts the
            order so price changes are re-reviewed.
        payment_method (str | None): Key from PAYMENT_METHODS for counter
            payment, or None for fully point-paid orders.

    Returns:
        dict: The stored receipt, extended with order_id and, when applicable,
        payment_method and a rewards summary.

    Raises:
        OrderError: For an invalid payment method, a checkout key owned by
            another browser, a stale expected_total, insufficient stock or
            points, or any cart validation failure.
    """
    if payment_method is not None and payment_method not in PAYMENT_METHODS:
        raise OrderError("Choose card, cash, or mobile pay.")
    with connect() as conn:
        # Same order and lock modes as the Java cashier: safe MAX+1 IDs across both apps.
        conn.execute("LOCK TABLE MenuItem, MenuItemInventory IN SHARE MODE")
        conn.execute("LOCK TABLE Inventory IN SHARE ROW EXCLUSIVE MODE")
        conn.execute("LOCK TABLE Orders, OrderItem IN EXCLUSIVE MODE")
        previous = conn.execute(
            """SELECT receipt, browser_key FROM customer_web_order
            WHERE checkout_key=%s""",
            (checkout_key,),
        ).fetchone()
        if previous:
            if str(previous["browser_key"]) != str(browser_key):
                raise OrderError("This checkout request is invalid.")
            return previous["receipt"]
        receipt, required = validate_cart(conn, cart)
        if receipt["total"] != expected_total:
            raise OrderError(
                "Menu prices changed. Review your updated total before placing the order."
            )
        check_redemption(conn, receipt, customer_id)
        if receipt.get("points_redeemed") and (
            rewards.spend(conn, customer_id, receipt["points_redeemed"]) is None
        ):
            raise OrderError("You no longer have enough points for this order.")
        order_id = conn.execute(
            "SELECT COALESCE(MAX(OrderID),0)+1 AS id FROM Orders"
        ).fetchone()["id"]
        line_id = conn.execute(
            "SELECT COALESCE(MAX(OrderItemID),0) AS id FROM OrderItem"
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO Orders (OrderID, OrderDate, OrderTime, Total)
            VALUES (%s, CURRENT_DATE, CURRENT_TIME, %s)""",
            (order_id, receipt["total"]),
        )
        for line in receipt["lines"]:
            line_id += 1
            conn.execute(
                """INSERT INTO OrderItem (OrderItemID, OrderID, MenuItemID, Qty)
                VALUES (%s,%s,%s,%s)""",
                (line_id, order_id, line["id"], line["quantity"]),
            )
            for selected, qty in Counter(line["selections"]).items():
                conn.execute(
                    """INSERT INTO OrderItemSelection (OrderItemID,MenuItemID,Qty)
                    VALUES (%s,%s,%s)""",
                    (line_id, selected, qty),
                )
        for inventory_id, needed in sorted(required.items()):
            changed = conn.execute(
                """UPDATE Inventory SET Quantity=Quantity-%s
                WHERE InventoryID=%s AND Active=TRUE AND Quantity >= %s""",
                (needed, inventory_id, needed),
            )
            if changed.rowcount != 1:
                raise OrderError(
                    "Inventory changed. Please review your order and try again."
                )
        receipt["order_id"] = order_id
        if payment_method and receipt["total"] != "0.00":
            receipt["payment_method"] = payment_method
        points_earned = 0
        if customer_id:
            # Earned on the pre-tax subtotal, in this transaction, so a failed order
            # awards nothing and a retried checkout replays the stored receipt above.
            receipt["rewards"] = rewards.award(conn, customer_id, receipt["subtotal"])
            if receipt.get("points_redeemed"):
                receipt["rewards"]["points_redeemed"] = receipt["points_redeemed"]
            points_earned = receipt["rewards"]["points_earned"]
        save_order_receipt(
            conn, customer_id, checkout_key, browser_key, receipt, points_earned
        )
        return receipt


def save_order_receipt(
    conn, customer_id, checkout_key, browser_key, receipt, points_earned
):
    """Store a receipt and its account association inside the order transaction.

    Shared by the customer app and the staff cashier so that orders placed at the
    register appear in the customer's Previous orders alongside web orders.

    Args:
        conn: Open database connection inside the order's transaction.
        customer_id (int): Rewards account the order belongs to.
        checkout_key (str): Idempotency key identifying this checkout attempt.
        browser_key (str): Browser identifier bound to the checkout session.
        receipt (dict): Receipt document (lines, totals, rewards) stored as JSONB;
            its ``order_id`` is used as the order reference.
        points_earned (int): Loyalty points awarded for the order.

    Side effects: inserts one row into ``customer_web_order``.
    """
    conn.execute(
        """INSERT INTO customer_web_order
        (order_id, customer_id, checkout_key, browser_key, receipt, points_earned)
        VALUES (%s,%s,%s,%s,%s,%s)""",
        (
            receipt["order_id"],
            customer_id,
            checkout_key,
            browser_key,
            Jsonb(receipt),
            points_earned,
        ),
    )


def google_customer(subject, name, email=None):
    """Find or create a customer associated with a verified Google subject.

    Creates the customer row and identity link on first sign-in and refreshes
    the stored email on later sign-ins. Runs under an exclusive table lock so
    concurrent first sign-ins cannot create duplicate accounts.

    Args:
        subject (str): Verified Google "sub" identifier.
        name (str): Display name, truncated to 150 characters for new accounts.
        email (str | None): Verified email address, if Google provided one.

    Returns:
        int: The existing or newly created customer_id.
    """
    with connect() as conn:
        conn.execute("LOCK TABLE customer IN EXCLUSIVE MODE")
        row = conn.execute(
            "SELECT customer_id FROM customer_google_identity WHERE google_subject=%s",
            (subject,),
        ).fetchone()
        if row:
            if email:
                conn.execute(
                    "UPDATE customer SET email=%s WHERE customer_id=%s",
                    (email, row["customer_id"]),
                )
            return row["customer_id"]
        customer_id = conn.execute(
            "SELECT COALESCE(MAX(customer_id),0)+1 AS id FROM customer"
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO customer(customer_id,phone,points,full_name,email)
            VALUES (%s,%s,0,%s,%s)""",
            (customer_id, "", name[:150], email),
        )
        conn.execute(
            "INSERT INTO customer_google_identity(google_subject,customer_id) VALUES (%s,%s)",
            (subject, customer_id),
        )
        return customer_id


def account(customer_id):
    """Read the public account fields and rewards tier for a customer ID.

    Args:
        customer_id (int): Customer identifier from the session.

    Returns:
        dict | None: full_name, points, and the rewards summary fields, or None
        when the account no longer exists.
    """
    with connect() as conn:
        customer = conn.execute(
            """SELECT full_name, points, lifetime_spend
            FROM customer WHERE customer_id=%s""",
            (customer_id,),
        ).fetchone()
        if not customer:
            return None
        details = rewards.summary(conn, customer)
    return {"full_name": customer["full_name"], "points": customer["points"], **details}


def recent_orders(customer_id, order_id=None):
    """Return only this account's orders within the past calendar month.

    Covers both web orders and orders a cashier rang up while the account was
    attached; the receipt's ``source`` field distinguishes them.

    Args:
        customer_id (int): Customer identifier; orders belonging to other
            accounts are never returned.
        order_id (int | None): Restrict the result to a single order, used by
            the reorder flow.

    Returns:
        list[dict]: Newest-first entries with order_id, an ISO "placed_at"
        timestamp, and the stored receipt.
    """
    with connect() as conn:
        rows = conn.execute(
            """SELECT w.order_id, o.OrderDate AS date,
                o.OrderTime AS time, w.receipt
            FROM customer_web_order w JOIN Orders o ON o.OrderID=w.order_id
            WHERE w.customer_id=%s
              AND o.OrderDate + o.OrderTime >= CURRENT_TIMESTAMP - INTERVAL '1 month'
              AND o.OrderDate + o.OrderTime <= CURRENT_TIMESTAMP
              AND (%s::integer IS NULL OR w.order_id=%s)
            ORDER BY o.OrderDate DESC, o.OrderTime DESC, w.order_id DESC""",
            (customer_id, order_id, order_id),
        ).fetchall()
    return [
        {
            "order_id": row["order_id"],
            "placed_at": f"{row['date'].isoformat()}T{row['time'].isoformat()}",
            "receipt": row["receipt"],
        }
        for row in rows
    ]
