"""Use a disposable database only: CUSTOMER_TEST_DATABASE_URL=... pytest src/staff/tests."""

import os
import re
from uuid import uuid4

import psycopg
import pytest

from src.app import create_app
from src.customer import db


@pytest.fixture
def database(monkeypatch):
    """Create an isolated test schema and remove it after the test."""
    dsn = os.environ.get("CUSTOMER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip(
            "Set CUSTOMER_TEST_DATABASE_URL to an empty, disposable PostgreSQL database."
        )
    schema = "staff_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
    real_connect = psycopg.connect

    def isolated_connection():
        """Connect to the disposable schema used by this test."""
        return real_connect(
            dsn, options=f"-c search_path={schema}", row_factory=db.dict_row
        )

    monkeypatch.setattr(db, "connect", isolated_connection)
    with db.connect() as conn:
        conn.execute("""
            CREATE TABLE MenuItem (MenuItemID INTEGER PRIMARY KEY, MenuItemName TEXT NOT NULL,
                Price NUMERIC(10,2) NOT NULL, Category TEXT, EntreeCount INTEGER DEFAULT 0,
                Active BOOLEAN DEFAULT TRUE);
            CREATE TABLE Inventory (InventoryID INTEGER PRIMARY KEY, ItemName TEXT, Unit TEXT,
                Minimum_Threshold NUMERIC, Quantity NUMERIC NOT NULL CHECK (Quantity >= 0),
                ShelfLifeDays INTEGER, Active BOOLEAN DEFAULT TRUE, UnitCost NUMERIC DEFAULT 0);
            CREATE TABLE MenuItemInventory (MenuItemID INTEGER REFERENCES MenuItem,
                InventoryID INTEGER REFERENCES Inventory, QuantityRequired NUMERIC);
            CREATE TABLE Orders (OrderID INTEGER PRIMARY KEY, OrderDate DATE, OrderTime TIME, Total NUMERIC);
            CREATE TABLE OrderItem (OrderItemID INTEGER PRIMARY KEY, OrderID INTEGER REFERENCES Orders,
                MenuItemID INTEGER REFERENCES MenuItem, Qty INTEGER);
            CREATE TABLE OrderItemSelection (OrderItemID INTEGER REFERENCES OrderItem,
                MenuItemID INTEGER REFERENCES MenuItem, Qty INTEGER, PRIMARY KEY (OrderItemID, MenuItemID));
            INSERT INTO MenuItem VALUES
                (1,'PLATE',11,'Meals',2,TRUE), (2,'FRIED RICE',5,'Sides',0,TRUE),
                (3,'ORANGE CHICKEN',6.5,'Entrees',0,TRUE), (4,'BLACK TEA - SMALL',2.1,'Drinks',0,TRUE),
                (5,'BLACK TEA - LARGE',2.9,'Drinks',0,TRUE), (6,'EGG ROLL',2,'Appetizers',0,TRUE),
                (7,'HOT & SOUR SOUP - CUP',3.5,'Sides',0,TRUE);
            INSERT INTO Inventory VALUES
                (1,'Plate Containers','each',2,10,365,TRUE,0.12), (2,'White Rice','lb',2,10,30,TRUE,0.5),
                (3,'Chicken','lb',2,10,5,TRUE,2.5), (4,'Tea Concentrate','oz',5,6,90,TRUE,4),
                (5,'Old Sauce','oz',1,0,30,FALSE,1);
            INSERT INTO MenuItemInventory VALUES (1,1,1),(2,2,1),(3,3,1),(4,4,1),(5,4,2),(6,5,1),(7,2,1);
        """)
        for name in (
            "001_customer_ordering.sql",
            "002_customer_rewards.sql",
            "004_customer_email.sql",
        ):
            conn.execute((db.ROOT / "src/customer/migrations" / name).read_text())
    yield
    with real_connect(dsn, autocommit=True) as conn:
        conn.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def client(database):
    """Build a Flask test client configured for the isolated database."""
    app = create_app(
        {"TESTING": True, "SECRET_KEY": "testing-only", "MANAGER_PIN": "4321"}
    )
    return app.test_client()


def csrf(client):
    """Return the test session CSRF token."""
    return client.get("/api/session").json["csrf"]


def form(client, path, data=None):
    """Submit a staff form with the session CSRF token."""
    return client.post(
        path, data={**(data or {}), "csrf": csrf(client)}, follow_redirects=True
    )


def flashes(response):
    """Extract flashed messages from rendered HTML, allowing wrapped attributes."""
    return re.findall(
        r'class="flash flash-\w+"\s+role="\w+">([^<]*)<',
        response.get_data(as_text=True),
    )


def manager(client):
    """Authenticate the test client as a manager."""
    assert "Inventory" in form(client, "/manager/login", {"pin": "4321"}).get_data(
        as_text=True
    )


def one(sql):
    """Read a single database row for test assertions."""
    with db.connect() as conn:
        return conn.execute(sql).fetchall()


def test_mode_select_links_all_three_interfaces(client):
    """Verify that mode select links all three interfaces."""
    page = client.get("/staff").get_data(as_text=True)
    assert (
        'href="/cashier"' in page
        and 'href="/manager/login"' in page
        and 'href="/"' in page
    )
    assert 'href="/staff"' in client.get("/").get_data(as_text=True)


def test_manager_pages_require_pin(client):
    """Verify that manager pages require pin."""
    for path in (
        "/manager/inventory",
        "/manager/menu",
        "/manager/orders",
        "/manager/reports",
    ):
        assert client.get(path).location.endswith("/manager/login")
    assert flashes(form(client, "/manager/login", {"pin": "1234"})) == [
        "Incorrect PIN."
    ]
    manager(client)
    assert client.get("/manager/reports").status_code == 200
    client.get("/manager/logout")
    assert client.get("/manager/inventory").status_code == 302


def test_manager_pages_have_accessible_titles_and_edit_controls(client):
    """Verify manager page headings, editable labels, and report buttons are accessible."""
    manager(client)

    inventory = client.get("/manager/inventory").get_data(as_text=True)
    assert '<h1 class="page-title">Inventory</h1>' in inventory
    assert (
        '<label class="sr-only" for="value-1">Amount for Plate Containers</label>'
        in inventory
    )
    assert ">Changes</th>" in inventory and ">Actions</th>" in inventory

    menu = client.get("/manager/menu").get_data(as_text=True)
    assert '<h1 class="page-title">Menu Items</h1>' in menu
    assert '<label class="sr-only" for="value-1">Price for PLATE</label>' in menu
    assert ">Changes</th>" in menu and ">Edit</th>" in menu and ">Actions</th>" in menu

    orders = client.get("/manager/orders").get_data(as_text=True)
    assert '<h1 class="page-title">Order History</h1>' in orders
    assert '<h2 id="order-title">Order items</h2>' in orders

    reports = client.get("/manager/reports").get_data(as_text=True)
    assert 'aria-label="Run restock report"' in reports
    assert 'aria-label="Run X-report"' in reports


def test_staff_posts_require_csrf(client):
    """Verify that staff posts require csrf."""
    response = client.post(
        "/cashier/add", data={"menu_item_id": 6, "category": "Appetizers"}
    )
    assert response.status_code == 403
    assert "Session expired" in response.get_data(as_text=True)
    assert client.post("/manager/login", data={"pin": "4321"}).status_code == 403


def test_cashier_menu_hides_items_with_discontinued_ingredients_and_groups_drinks(
    client,
):
    """Verify that cashier menu hides items with discontinued ingredients and groups drinks."""
    assert "EGG ROLL" not in client.get("/cashier?category=Appetizers").get_data(
        as_text=True
    )
    drinks = client.get("/cashier?category=Drinks").get_data(as_text=True)
    assert "drink=BLACK+TEA" in drinks
    sizes = client.get("/cashier?category=Drinks&drink=BLACK TEA").get_data(
        as_text=True
    )
    assert sizes.index("Small") < sizes.index("Large")
    meal = client.get("/cashier/meal/1").get_data(as_text=True)
    assert "ORANGE CHICKEN" in meal and "SOUP" not in meal


def test_cashier_checkout_records_selections_and_deducts_stock(client):
    """Verify that cashier checkout records selections and deducts stock."""
    page = form(
        client, "/cashier/add", {"menu_item_id": 1, "selection": ["2", "3", "3"]}
    ).get_data(as_text=True)
    assert "PLATE / FRIED RICE / ORANGE CHICKEN / ORANGE CHICKEN" in page
    form(client, "/cashier/add", {"menu_item_id": 5, "category": "Drinks"})
    done = form(client, "/cashier/checkout")
    assert flashes(done) == [
        "Order #1 submitted. Total: $15.05. Thank you, have a nice day!"
    ]
    assert float(one("SELECT Total FROM Orders")[0]["total"]) == 15.05
    assert one("SELECT Qty FROM OrderItemSelection WHERE MenuItemID = 3")[0]["qty"] == 2
    stock = {
        r["inventoryid"]: r["quantity"]
        for r in one("SELECT InventoryID, Quantity FROM Inventory")
    }
    assert [float(stock[i]) for i in (1, 2, 3, 4)] == [9, 9, 8, 4]
    assert "No items yet" in client.get("/cashier").get_data(as_text=True)


def test_combined_cart_stock_is_checked_for_new_and_duplicated_lines(client):
    """Verify that combined cart stock is checked for new and duplicated lines."""
    form(client, "/cashier/add", {"menu_item_id": 5})  # 2 oz of 6
    form(client, "/cashier/add", {"menu_item_id": 5})  # 4 oz
    key = re.findall(
        r"/cashier/duplicate/(\d+)", client.get("/cashier").get_data(as_text=True)
    )[0]
    form(client, f"/cashier/duplicate/{key}")  # 6 oz: exactly enough
    assert flashes(form(client, f"/cashier/duplicate/{key}")) == [
        "Cannot duplicate item: Not enough Tea Concentrate for this order."
    ]
    assert flashes(form(client, "/cashier/add", {"menu_item_id": 4})) == [
        "Cannot add item: Not enough Tea Concentrate for this order."
    ]
    assert (
        client.get("/cashier").get_data(as_text=True).count("/cashier/duplicate/") == 3
    )


def test_edit_meal_prices_extras_and_keeps_one_side_and_entree(client):
    """Verify that edit meal prices extras and keeps one side and entree."""
    form(client, "/cashier/add", {"menu_item_id": 1, "selection": ["2", "3", "3"]})
    key = re.findall(
        r"/cashier/edit/(\d+)", client.get("/cashier").get_data(as_text=True)
    )[0]
    url = f"/cashier/edit/{key}"
    page = form(
        client, url, {"comp": ["2", "3", "3"], "op": "add-Entrees", "pick-Entrees": "3"}
    )
    text = page.get_data(as_text=True)
    assert "Meal price: $17.50" in text and "+$6.50" in text
    text = form(client, url, {"comp": ["2", "3"], "op": "remove-0"}).get_data(
        as_text=True
    )
    assert "A meal must keep at least one side and one entree." in text
    form(client, url, {"comp": ["2", "3", "3", "3"], "op": "save"})
    ticket = client.get("/cashier").get_data(as_text=True)
    assert (
        "PLATE / FRIED RICE / ORANGE CHICKEN / ORANGE CHICKEN / ORANGE CHICKEN"
        in ticket
    )
    assert "$17.50" in ticket
    form(client, "/cashier/checkout")
    assert one("SELECT Qty FROM OrderItemSelection WHERE MenuItemID = 3")[0]["qty"] == 3
    assert (
        float(
            one("SELECT Quantity FROM Inventory WHERE InventoryID = 3")[0]["quantity"]
        )
        == 7
    )


def test_cashier_redeems_meal_by_email_and_charges_for_extras(client):
    """Cover email lookup, discounted checkout, and point deduction."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO customer (customer_id, phone, full_name, email, points) "
            "VALUES (1, '', 'Test Customer', 'Guest@example.com', 3000)"
        )
    form(client, "/cashier/add", {"menu_item_id": 1, "selection": ["2", "3", "3"]})
    form(client, "/cashier/edit/1", {"comp": ["2", "3", "3", "3"], "op": "save"})
    form(client, "/cashier/reward/customer", {"email": " guest@EXAMPLE.COM "})
    data = {"line": 1}
    page = form(client, "/cashier/reward", data)
    assert "Points reward" in page.get_data(as_text=True)
    assert "Charge $7.04?" in page.get_data(as_text=True)
    assert one("SELECT points FROM customer") == [{"points": 3000}]
    assert "Points reward" not in form(
        client, "/cashier/reward", {"action": "clear"}
    ).get_data(as_text=True)
    form(client, "/cashier/reward", data)

    # Another order can spend the points after the cashier previews the discount.
    with db.connect() as conn:
        conn.execute("UPDATE customer SET points = 100")
    failed = form(client, "/cashier/checkout")
    assert flashes(failed) == [
        "Order failed: The account no longer has enough points for this meal."
    ]
    assert one("SELECT OrderID FROM Orders") == []
    inventory = "SELECT Quantity FROM Inventory WHERE InventoryID = 3"
    assert one(inventory) == [{"quantity": 10}]
    assert "Reward applied" in failed.get_data(as_text=True)

    with db.connect() as conn:
        conn.execute("UPDATE customer SET points = 3000")
        conn.execute("ALTER TABLE Orders ADD CHECK (Total >= 10)")
    assert any(
        message.startswith("Order failed:")
        for message in flashes(form(client, "/cashier/checkout"))
    )
    assert one("SELECT points FROM customer") == [{"points": 3000}]
    assert one(inventory) == [{"quantity": 10}]
    with db.connect() as conn:
        conn.execute("ALTER TABLE Orders DROP CONSTRAINT orders_total_check")

    done = form(client, "/cashier/checkout")
    assert "Redeemed 2,500 points." in flashes(done)
    assert (
        "Order #1 submitted. Total: $7.04. Thank you, have a nice day!" in flashes(done)
    )
    assert "Earned 65 points." in flashes(done)
    assert one("SELECT points, lifetime_spend FROM customer") == [
        {"points": 565, "lifetime_spend": db.money("6.50")}
    ]
    assert one(inventory) == [{"quantity": 7}]
    assert "No items yet" in done.get_data(as_text=True)
    with client.session_transaction() as session:
        session["customer_id"] = 1
    receipt = client.get("/api/orders").json["orders"][0]["receipt"]
    assert receipt["total"] == "7.04"
    assert receipt["lines"][0]["choice_names"] == ["FRIED RICE", "ORANGE CHICKEN"] + [
        "ORANGE CHICKEN", "ORANGE CHICKEN"
    ]
    assert receipt["lines"][0]["redeemed"]
    assert receipt["rewards"]["points_redeemed"] == 2500


def test_cashier_attaches_account_and_awards_points_on_drink_purchase(client):
    """An account with zero points can earn on a ticket without an eligible meal."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO customer (customer_id, phone, full_name, email, points) "
            "VALUES (1, '', 'Test Customer', 'guest@example.com', 0)"
        )
    form(client, "/cashier/add", {"menu_item_id": 4, "category": "Drinks"})
    assert "Customer email" in client.get("/cashier").get_data(as_text=True)
    attached = form(client, "/cashier/reward/customer", {"email": "guest@example.com"})
    assert "Rewards account attached" in attached.get_data(as_text=True)
    assert one("SELECT points FROM customer") == [{"points": 0}]
    with client.session_transaction() as session:
        pending_ticket = dict(session)
    done = form(client, "/cashier/checkout")
    assert "Earned 21 points." in flashes(done)
    assert one("SELECT points, lifetime_spend FROM customer") == [
        {"points": 21, "lifetime_spend": db.money("2.10")}
    ]
    with client.session_transaction() as session:
        session.update(pending_ticket)
    assert "Order #1 submitted" in " ".join(flashes(form(client, "/cashier/checkout")))
    next_ticket = form(client, "/cashier/add", {"menu_item_id": 4})
    assert "Customer email" in next_ticket.get_data(as_text=True)
    assert "Earned 21 points." not in flashes(form(client, "/cashier/checkout"))
    assert one("SELECT points FROM customer") == [{"points": 21}]

    with client.session_transaction() as session:
        session["customer_id"] = 1
    orders = client.get("/api/orders").json["orders"]
    assert [order["order_id"] for order in orders] == [1]
    receipt = orders[0]["receipt"]
    assert receipt["source"] == "cashier"
    assert receipt["lines"][0]["name"] == "BLACK TEA - SMALL"
    assert receipt["rewards"]["points_earned"] == 21

    def reorder():
        return client.post("/api/orders/1/reorder", headers={"X-CSRF-Token": csrf(client)})

    assert reorder().json["cart"] == [{"id": 4, "quantity": 1, "selections": []}]
    other = db.google_customer("another-customer", "Other Customer")
    with client.session_transaction() as session:
        session["customer_id"] = other
    assert client.get("/api/orders").json["orders"] == []
    assert reorder().status_code == 404


def test_customer_and_cashier_orders_share_order_ids_and_history(client):
    """Verify that customer and cashier orders share order ids and history."""
    quote = client.post(
        "/api/quote",
        json={"cart": [{"id": 6, "quantity": 1}]},
        headers={"X-CSRF-Token": csrf(client)},
    )
    assert quote.status_code == 409  # egg roll uses a discontinued ingredient
    client.post("/auth/guest", json={}, headers={"X-CSRF-Token": csrf(client)})
    cart = [{"id": 4, "quantity": 1, "selections": []}]
    total = client.post(
        "/api/quote", json={"cart": cart}, headers={"X-CSRF-Token": csrf(client)}
    ).json["total"]
    web = client.post(
        "/api/orders",
        json={"cart": cart, "expected_total": total, "checkout_key": str(uuid4())},
        headers={"X-CSRF-Token": csrf(client)},
    )
    assert web.status_code == 201 and web.json["order_id"] == 1
    form(client, "/cashier/add", {"menu_item_id": 4})
    assert "Order #2 submitted" in flashes(form(client, "/cashier/checkout"))[0]
    manager(client)
    history = client.get("/manager/orders").get_data(as_text=True)
    assert (
        'data-order="1"' in history
        and 'data-order="2"' in history
        and "2 orders today" in history
    )
    assert (
        client.get("/manager/orders/2.json").json["items"][0]["name"]
        == "BLACK TEA - SMALL"
    )


def test_inventory_management(client):
    """Verify that inventory management."""
    manager(client)
    assert flashes(
        form(client, "/manager/inventory", {"value_3": "12.5", "orig_3": "10.00"})
    ) == ["Saved 1 change(s)."]
    assert flashes(
        form(client, "/manager/inventory", {"value_3": "-1", "orig_3": "12.50"})
    ) == ["Values must be non-negative numbers."]
    item = {"unit": "lb", "threshold": "1", "quantity": "4", "shelf_life": "3"}
    assert "already exists" in form(
        client, "/manager/inventory/add", {**item, "name": "chicken"}
    ).get_data(as_text=True)
    assert "is discontinued" in form(
        client, "/manager/inventory/add", {**item, "name": "old sauce"}
    ).get_data(as_text=True)
    assert flashes(
        form(client, "/manager/inventory/add", {**item, "name": "Broccoli"})
    ) == ["&#34;Broccoli&#34; was added to inventory."]
    assert flashes(
        form(client, "/manager/inventory/reactivate", {"item_id": "5", "quantity": "8"})
    ) == ["&#34;Old Sauce&#34; was reactivated."]
    assert flashes(
        form(client, "/manager/inventory/6/discontinue", {"name": "Broccoli"})
    ) == ["&#34;Broccoli&#34; was discontinued from inventory."]
    rows = {
        r["itemname"]: (float(r["quantity"]), r["active"])
        for r in one("SELECT ItemName, Quantity, Active FROM Inventory")
    }
    assert (
        rows["Chicken"] == (12.5, True)
        and rows["Old Sauce"] == (8, True)
        and rows["Broccoli"] == (4, False)
    )


def test_menu_management(client):
    """Verify that menu management."""
    manager(client)
    assert flashes(
        form(client, "/manager/menu", {"value_4": "2.25", "orig_4": "2.10"})
    ) == ["Saved 1 change(s)."]
    bad = form(
        client,
        "/manager/menu/add",
        {"name": "Beef Bowl", "price": "9", "category": "Meals", "qty_3": "0.1234"},
    )
    assert "at most three decimal places" in bad.get_data(as_text=True)
    form(
        client,
        "/manager/menu/add",
        {
            "name": "Beef Bowl",
            "price": "9",
            "category": "Meals",
            "qty_1": "1",
            "qty_3": "0.5",
        },
    )
    assert len(one("SELECT * FROM MenuItemInventory WHERE MenuItemID = 8")) == 2
    form(client, "/manager/menu/8/discontinue", {"name": "Beef Bowl"})
    assert flashes(
        form(
            client,
            "/manager/menu/add",
            {"name": "beef bowl", "price": "9.5", "category": "Meals"},
        )
    ) == ["&#34;beef bowl&#34; was reactivated on the menu."]
    row = one("SELECT Price, Active FROM MenuItem WHERE MenuItemID = 8")[0]
    assert (float(row["price"]), row["active"]) == (9.5, True)


def test_menu_edit_updates_classification_and_replaces_recipe(client):
    """Verify that menu editing preloads the recipe and saves both changes together."""
    path = "/manager/menu/6/edit"
    assert client.get(path).status_code == 302
    manager(client)
    assert f'href="{path}"' in client.get("/manager/menu").get_data(as_text=True)
    page = client.get(path).get_data(as_text=True)
    assert "Old Sauce (discontinued)" in page
    assert re.search(r'name="qty_5"[^>]+value="1.0"', page)
    assert "<option selected>Appetizers</option>" in page
    invalid = form(client, path, {"category": "Meals", "qty_5": "2"})
    assert "Discontinued ingredients can only be kept or removed." in invalid.get_data(
        as_text=True
    )
    assert one("SELECT Category FROM MenuItem WHERE MenuItemID = 6") == [
        {"category": "Appetizers"}
    ]
    assert flashes(
        form(client, path, {"category": "Meals", "entree_count": "2", "qty_1": "1.25"})
    ) == ["&#34;EGG ROLL&#34; was updated."]
    row = one("SELECT Category, EntreeCount, Price FROM MenuItem WHERE MenuItemID = 6")[0]
    assert (row["category"], row["entreecount"], row["price"]) == ("Meals", 2, 2)
    assert one(
        "SELECT InventoryID, QuantityRequired FROM MenuItemInventory WHERE MenuItemID = 6"
    ) == [{"inventoryid": 1, "quantityrequired": 1.25}]
    assert "<span>Entree 2</span>" in client.get("/cashier/meal/6").get_data(as_text=True)


def test_menu_reactivation_preserves_item_and_recipe(client):
    """Verify that menu reactivation preserves item and recipe."""
    manager(client)
    assert "Reactivate Item" in client.get("/manager/menu").get_data(as_text=True)
    assert "There are no discontinued menu items" in form(
        client, "/manager/menu/reactivate"
    ).get_data(as_text=True)
    form(client, "/manager/menu/3/discontinue")
    page = client.get("/manager/menu/reactivate").get_data(as_text=True)
    assert "ORANGE CHICKEN" in page and "EGG ROLL" not in page
    assert "Select a discontinued menu item." in form(
        client, "/manager/menu/reactivate", {"item_id": "6"}
    ).get_data(as_text=True)
    before = one("SELECT * FROM MenuItemInventory WHERE MenuItemID = 3")
    assert flashes(form(client, "/manager/menu/reactivate", {"item_id": "3"})) == [
        "&#34;ORANGE CHICKEN&#34; was reactivated."
    ]
    row = one("SELECT Price, Category, Active FROM MenuItem WHERE MenuItemID = 3")[0]
    assert (float(row["price"]), row["category"], row["active"]) == (
        6.5,
        "Entrees",
        True,
    )
    assert one("SELECT * FROM MenuItemInventory WHERE MenuItemID = 3") == before


def test_create_menu_item_supports_all_categories(client):
    """Verify that create menu item supports all categories."""
    manager(client)
    page = client.get("/manager/menu/add").get_data(as_text=True)
    for category in ("Appetizers", "Meals", "Entrees", "Sides", "Extras", "Drinks"):
        assert f">{category}</option>" in page
        response = form(
            client,
            "/manager/menu/add",
            {"name": f"New {category}", "price": "3", "category": category},
        )
        assert "was added to the menu." in response.get_data(as_text=True)
    assert "Choose a category." in form(
        client,
        "/manager/menu/add",
        {"name": "Invalid", "price": "3", "category": "Unknown"},
    ).get_data(as_text=True)


def test_reports_show_profit_margin_and_restock_at_threshold(client):
    """Verify that reports show profit margin and restock at threshold."""
    form(client, "/cashier/add", {"menu_item_id": 1, "selection": ["2", "3", "3"]})
    form(
        client, "/cashier/checkout"
    )  # plate $11 + tax; cost 0.12 + 0.5 + 2 * 2.5 = 5.62
    with db.connect() as conn:
        conn.execute(
            "UPDATE Inventory SET Quantity = Minimum_Threshold WHERE InventoryID = 2"
        )
    manager(client)
    page = " ".join(client.get("/manager/reports").get_data(as_text=True).split())
    assert (
        "$11.00 revenue, $5.38 est. profit" in page and "-$0.50" in page
    )  # sales: 11.00 - 5.62 recipe cost
    assert (
        "1 days, $11.91 revenue, $6.29 estimated profit" in page
    )  # daily margin (Orders.Total)
    assert "1 items need restocking" in page and "White Rice" in page
    assert "Today&#39;s Sales: $11.91" in page and "<svg" in page
    bad = client.get(
        "/manager/reports?sales_from=2026-11-05T00:00&sales_to=2026-11-01T00:00"
    )
    assert "Start must be on or before end" in bad.get_data(as_text=True)


def test_database_outage_shows_error_page_without_details(client, monkeypatch):
    """Verify that database outage shows error page without details."""

    def unavailable():
        """Simulate an unavailable database connection."""
        raise psycopg.OperationalError("secret connection details")

    monkeypatch.setattr(db, "connect", unavailable)
    response = client.get("/cashier")
    assert response.status_code == 503
    assert "secret" not in response.get_data(as_text=True)


def test_kitchen_restock_requires_pin_and_shows_current_low_inventory(client):
    """Check kitchen access, the empty report, and active stock at or below minimum."""
    client.application.config["KITCHEN_PIN"] = "5678"
    path = "/kitchen/restock"
    assert client.get(path).location == "/kitchen/login"
    login = client.post(
        "/kitchen/login", data={"pin": "5678", "csrf": csrf(client)}
    )
    assert login.location == "/kitchen"
    assert b"No active inventory items need restocking." in client.get(path).data

    with db.connect() as conn:
        conn.execute(
            "UPDATE Inventory SET Quantity = Minimum_Threshold WHERE InventoryID = 2"
        )
        conn.execute("UPDATE Inventory SET Quantity = 0 WHERE InventoryID = 3")

    report = client.get(path)
    assert report.status_code == 200
    assert b'aria-current="page">Low inventory</a>' in report.data
    assert b'href="/kitchen/restock">Refresh</a>' in report.data
    assert b"White Rice" in report.data and b"Chicken" in report.data
    assert b"Tea Concentrate" not in report.data and b"Old Sauce" not in report.data
    form(client, "/kitchen/logout")
    assert client.get(path).location == "/kitchen/login"


def test_kitchen_board_shows_only_today_and_advances_orders(database):
    """Exercise kitchen access, date boundaries, ticket details, and completion."""
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "testing-only",
            "KITCHEN_PIN": "5678",
            "MANAGER_PIN": "4321",
        }
    )
    client = app.test_client()
    with db.connect() as conn:
        migration = db.ROOT / "src/kitchen/migrations/001_order_status.sql"
        conn.execute(migration.read_text())
        conn.execute("""
            INSERT INTO Orders VALUES
                (101, CURRENT_DATE, '12:00', 11),
                (102, CURRENT_DATE - 1, '12:00', 11),
                (103, CURRENT_DATE - 1, '12:00', 11);
            UPDATE kitchen_order SET status_code = 'finished' WHERE order_id = 103;
            INSERT INTO OrderItem VALUES (1, 101, 1, 1);
            INSERT INTO OrderItemSelection VALUES (1, 3, 2);
        """)

    assert b'href="/kitchen"' in client.get("/staff").data
    assert client.get("/kitchen").location == "/kitchen/login"
    manager(client)
    assert client.get("/kitchen").location == "/kitchen/login"
    assert b"Incorrect PIN" in form(client, "/kitchen/login", {"pin": "wrong"}).data
    ordered = form(client, "/kitchen/login", {"pin": "5678"}).data
    assert b"Order #101" in ordered and b"Order #102" not in ordered
    assert "2 × ORANGE CHICKEN".encode() in ordered
    assert b"Start order for order 101" in ordered
    assert b'href="/kitchen/restock"' in ordered
    assert b'aria-current="page">Active</a>' in ordered
    assert b'href="/kitchen">Refresh</a>' in ordered

    assert client.post("/kitchen/orders/101/start").status_code == 403
    assert b"no longer on today" in form(client, "/kitchen/orders/102/start").data
    working = form(client, "/kitchen/orders/101/start").data
    assert b"Mark completed for order 101" in working
    assert b"Order #101" not in form(client, "/kitchen/orders/101/complete").data
    assert b"The order status changed" in form(client, "/kitchen/orders/101/start").data

    completed = client.get("/kitchen?view=completed").data
    assert b"Order #101" in completed and b"Order #103" not in completed
    assert b"Order #102" not in completed
    assert b'href="/kitchen/restock"' in completed
    assert b'aria-current="page">Completed</a>' in completed
    assert b'href="/kitchen?view=completed">Refresh</a>' in completed
    form(client, "/kitchen/logout")
    assert client.get("/kitchen").location == "/kitchen/login"
