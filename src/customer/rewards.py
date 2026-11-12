"""Customer rewards: tier lookup and points earned on pre-tax spending."""

from decimal import ROUND_FLOOR, Decimal


def tier_for_spend(conn, lifetime_spend):
    """Return the tier row for a lifetime pre-tax spend, plus the next tier if any."""
    tiers = conn.execute(
        """SELECT tier_name, min_lifetime_spend, points_per_dollar
        FROM reward_tier ORDER BY min_lifetime_spend"""
    ).fetchall()
    spend = Decimal(str(lifetime_spend))
    current = None
    upcoming = None
    for tier in tiers:
        if Decimal(str(tier["min_lifetime_spend"])) <= spend:
            current = tier
        elif upcoming is None:
            upcoming = tier
    if current is None:
        raise RuntimeError("Rewards tiers are not configured.")
    return current, upcoming


def points_for(subtotal, points_per_dollar):
    """Return whole points for a pre-tax subtotal; partial points are dropped."""
    points = Decimal(str(subtotal)) * points_per_dollar
    return int(points.to_integral_value(rounding=ROUND_FLOOR))


def award(conn, customer_id, subtotal):
    """Add points and lifetime spend for one order inside the caller's transaction.

    Points use the tier the customer held before this order; the order's spend can
    then move them to a higher tier for their next order.
    """
    customer = conn.execute(
        "SELECT lifetime_spend FROM customer WHERE customer_id=%s FOR UPDATE",
        (customer_id,),
    ).fetchone()
    if not customer:
        raise RuntimeError("The signed-in customer account no longer exists.")
    tier, _ = tier_for_spend(conn, customer["lifetime_spend"])
    earned = points_for(subtotal, tier["points_per_dollar"])
    updated = conn.execute(
        """UPDATE customer
        SET points = points + %s, lifetime_spend = lifetime_spend + %s
        WHERE customer_id=%s
        RETURNING points, lifetime_spend""",
        (earned, Decimal(str(subtotal)), customer_id),
    ).fetchone()
    new_tier, _ = tier_for_spend(conn, updated["lifetime_spend"])
    return {
        "points_earned": earned,
        "points_per_dollar": tier["points_per_dollar"],
        "points_balance": updated["points"],
        "tier": new_tier["tier_name"],
    }


def summary(conn, customer):
    """Describe a customer's tier, earning rate, and progress to the next tier."""
    tier, upcoming = tier_for_spend(conn, customer["lifetime_spend"])
    spend = Decimal(str(customer["lifetime_spend"]))
    return {
        "tier": tier["tier_name"],
        "points_per_dollar": tier["points_per_dollar"],
        "lifetime_spend": str(spend.quantize(Decimal(".01"))),
        "next_tier": upcoming["tier_name"] if upcoming else None,
        "spend_to_next_tier": (
            str((Decimal(str(upcoming["min_lifetime_spend"])) - spend).quantize(
                Decimal(".01")
            ))
            if upcoming
            else None
        ),
    }
