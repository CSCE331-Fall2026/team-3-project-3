"""Rewards tests; use a disposable database: CUSTOMER_TEST_DATABASE_URL=... pytest."""

from decimal import Decimal
from uuid import uuid4

from src.customer import db, rewards
from src.customer.tests.test_ordering import client, database, plate, post  # noqa: F401


def sign_in(client, subject="rewards-customer"):
    """Create a Google-linked customer and sign the test client in as them."""
    customer_id = db.google_customer(subject, "Rewards Customer")
    with client.session_transaction() as session:
        session["customer_id"] = customer_id
    return customer_id


def place_order(client, cart):
    """Quote and place a cart, returning the checkout response."""
    quote = post(client, "/api/quote", {"cart": cart}).json
    return post(
        client,
        "/api/orders",
        {
            "cart": cart,
            "checkout_key": str(uuid4()),
            "expected_total": quote["total"],
        },
    )


def customer_row(customer_id):
    """Read a customer's stored points and lifetime spend."""
    with db.connect() as conn:
        return conn.execute(
            "SELECT points, lifetime_spend FROM customer WHERE customer_id=%s",
            (customer_id,),
        ).fetchone()


def test_points_use_pretax_subtotal_and_partial_points_are_dropped():
    """Verify that points come from the subtotal and round down."""
    assert rewards.points_for("17.50", 10) == 175
    assert rewards.points_for("3.49", 10) == 34
    assert rewards.points_for("3.49", 13) == 45
    assert rewards.points_for("0.09", 11) == 0


def test_signed_in_order_earns_basic_points(client):
    """Verify that a new customer earns 10 points per pre-tax dollar."""
    customer_id = sign_in(client)
    response = place_order(client, plate())
    assert response.status_code == 201
    receipt = response.json
    # Plate is $11.00 pre-tax ($11.91 with tax); points ignore the tax.
    assert receipt["subtotal"] == "11.00"
    assert receipt["rewards"] == {
        "points_earned": 110,
        "points_per_dollar": 10,
        "points_balance": 110,
        "tier": "Basic",
    }
    assert customer_row(customer_id) == {
        "points": 110,
        "lifetime_spend": Decimal("11.00"),
    }
    with db.connect() as conn:
        assert (
            conn.execute("SELECT points_earned FROM customer_web_order").fetchone()[
                "points_earned"
            ]
            == 110
        )


def test_guest_orders_earn_nothing(client):
    """Verify that guest checkouts do not award points."""
    post(client, "/auth/guest", {})
    receipt = place_order(client, plate()).json
    assert "rewards" not in receipt
    with db.connect() as conn:
        assert (
            conn.execute("SELECT points_earned FROM customer_web_order").fetchone()[
                "points_earned"
            ]
            == 0
        )


def test_tier_rates_and_promotion_after_order(client):
    """Verify that each tier earns its rate and spend moves customers up a tier."""
    customer_id = sign_in(client)
    expected = [
        (Decimal("0"), "Basic", 10),
        (Decimal("100"), "Black Panda", 11),
        (Decimal("250"), "Red Panda", 12),
        (Decimal("500"), "Po", 13),
    ]
    for spend, tier, rate in expected:
        with db.connect() as conn:
            conn.execute(
                "UPDATE customer SET points=0, lifetime_spend=%s WHERE customer_id=%s",
                (spend, customer_id),
            )
        receipt = place_order(client, plate()).json
        assert receipt["rewards"]["points_per_dollar"] == rate
        assert receipt["rewards"]["points_earned"] == 11 * rate
        assert receipt["rewards"]["tier"] == tier

    # $95 + an $11 order earns at Basic, then lands in Black Panda.
    with db.connect() as conn:
        conn.execute(
            "UPDATE customer SET points=0, lifetime_spend=95 WHERE customer_id=%s",
            (customer_id,),
        )
    receipt = place_order(client, plate()).json
    assert receipt["rewards"]["points_earned"] == 110
    assert receipt["rewards"]["tier"] == "Black Panda"


def test_session_reports_tier_progress(client):
    """Verify that the account API exposes tier and progress to the next tier."""
    customer_id = sign_in(client)
    customer = client.get("/api/session").json["customer"]
    assert customer["tier"] == "Basic"
    assert customer["points_per_dollar"] == 10
    assert customer["next_tier"] == "Black Panda"
    assert customer["spend_to_next_tier"] == "100.00"
    with db.connect() as conn:
        conn.execute(
            "UPDATE customer SET lifetime_spend=612.40 WHERE customer_id=%s",
            (customer_id,),
        )
    customer = client.get("/api/session").json["customer"]
    assert customer["tier"] == "Po"
    assert customer["lifetime_spend"] == "612.40"
    assert customer["next_tier"] is None
    assert customer["spend_to_next_tier"] is None


def test_retried_checkout_does_not_award_twice(client):
    """Verify that replaying the same checkout request keeps one award."""
    customer_id = sign_in(client)
    quote = post(client, "/api/quote", {"cart": plate()}).json
    body = {
        "cart": plate(),
        "checkout_key": str(uuid4()),
        "expected_total": quote["total"],
    }
    first = post(client, "/api/orders", body).json
    again = post(client, "/api/orders", body).json
    assert first == again
    assert customer_row(customer_id)["points"] == 110


def test_failed_checkout_awards_nothing(client, monkeypatch):
    """Verify that a rolled-back order leaves points and spend unchanged."""
    customer_id = sign_in(client)
    quote = post(client, "/api/quote", {"cart": plate()}).json

    def fail(*_args):
        """Simulate a failure after points are awarded but before commit."""
        raise db.OrderError("Simulated failure.")

    original_award = rewards.award

    def award_then_fail(conn, cid, subtotal):
        """Award points, then fail so the transaction must roll back."""
        original_award(conn, cid, subtotal)
        fail()

    monkeypatch.setattr(rewards, "award", award_then_fail)
    response = post(
        client,
        "/api/orders",
        {
            "cart": plate(),
            "checkout_key": str(uuid4()),
            "expected_total": quote["total"],
        },
    )
    assert response.status_code == 409
    assert customer_row(customer_id) == {"points": 0, "lifetime_spend": Decimal("0")}
