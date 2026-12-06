"""Kitchen order queue: read tracked orders and change their status."""

from ..customer import db as customer_db

# Allowed changes. Each status may also step back one stage to undo a mis-tap, and
# pending may jump straight to finished for quick items like drinks.
TRANSITIONS = {
    "pending": {"working", "finished"},
    "working": {"pending", "finished"},
    "finished": {"working"},
}
ACTIVE_STATUSES = ("pending", "working")


class KitchenError(ValueError):
    """A status change that is not allowed; the message is safe to show staff.

    Raised when an unknown status is supplied or the requested transition is
    not listed in ``TRANSITIONS`` for the order's current status. The
    exception message is written for kitchen staff and contains no internal
    details, so callers may display it directly.
    """


class OrderNotTracked(LookupError):
    """The order has no kitchen status (it does not exist or predates tracking).

    Raised when a ``kitchen_order`` row cannot be found for the requested
    order ID, or when a current-day constraint is enforced and the order was
    not placed today.
    """


def statuses():
    """Return every status in display order.

    Returns:
        list[psycopg.rows.Row]: One row per status with the keys ``code``
        (status code string), ``name`` (display name), and ``sort_order``,
        ordered by ``sort_order``.
    """
    with customer_db.connect() as conn:
        return conn.execute(
            """SELECT status_code AS code, display_name AS name, sort_order
            FROM order_status ORDER BY sort_order"""
        ).fetchall()


_ORDER_FIELDS = """
    k.order_id, k.status_code AS status, k.updated_at,
    o.OrderDate + o.OrderTime AS placed_at, o.Total AS total,
    CASE WHEN w.order_id IS NULL THEN 'cashier' ELSE 'kiosk' END AS source,
    GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (LOCALTIMESTAMP - (o.OrderDate + o.OrderTime)))
        / 60))::INTEGER AS minutes_waiting
"""
_ORDER_JOINS = """
    FROM kitchen_order k
    JOIN Orders o ON o.OrderID = k.order_id
    LEFT JOIN customer_web_order w ON w.order_id = k.order_id
"""


def _with_items(conn, rows):
    """Attach each order's items and meal choices, and format values for JSON.

    Fetches order lines and their selected meal components for all orders in
    one pair of queries, then reshapes each order row into a plain dict of
    JSON-ready values: datetimes become ISO strings and the total becomes a
    decimal string.

    Args:
        conn: An open customer-database connection used for the lookups.
        rows: Order rows from one of the queue queries; each row must have the
            fields selected by ``_ORDER_FIELDS``.

    Returns:
        list[dict]: One dict per order with the keys ``order_id``, ``status``,
        ``source``, ``placed_at``, ``updated_at``, ``minutes_waiting``,
        ``total``, and ``items``. Each item is a dict of ``name``,
        ``quantity``, and ``choices`` (a list of ``name``/``quantity`` dicts).
        An empty ``rows`` input yields an empty list without querying.
    """
    if not rows:
        return []
    ids = [row["order_id"] for row in rows]
    lines = conn.execute(
        """SELECT oi.OrderID AS order_id, oi.OrderItemID AS line_id,
            m.MenuItemName AS name, oi.Qty AS quantity
        FROM OrderItem oi JOIN MenuItem m ON m.MenuItemID = oi.MenuItemID
        WHERE oi.OrderID = ANY(%s)
        ORDER BY oi.OrderItemID""",
        (ids,),
    ).fetchall()
    choices = conn.execute(
        """SELECT s.OrderItemID AS line_id, m.MenuItemName AS name, s.Qty AS quantity
        FROM OrderItemSelection s
        JOIN OrderItem oi ON oi.OrderItemID = s.OrderItemID
        JOIN MenuItem m ON m.MenuItemID = s.MenuItemID
        WHERE oi.OrderID = ANY(%s)
        ORDER BY s.OrderItemID, m.MenuItemName""",
        (ids,),
    ).fetchall()
    by_line = {}
    for choice in choices:
        by_line.setdefault(choice["line_id"], []).append(
            {"name": choice["name"], "quantity": choice["quantity"]}
        )
    by_order = {}
    for line in lines:
        by_order.setdefault(line["order_id"], []).append(
            {
                "name": line["name"],
                "quantity": line["quantity"],
                "choices": by_line.get(line["line_id"], []),
            }
        )
    return [
        {
            "order_id": row["order_id"],
            "status": row["status"],
            "source": row["source"],
            "placed_at": row["placed_at"].isoformat(),
            "updated_at": row["updated_at"].isoformat(),
            "minutes_waiting": row["minutes_waiting"],
            "total": str(row["total"]),
            "items": by_order.get(row["order_id"], []),
        }
        for row in rows
    ]


def active_orders(status=None):
    """Return pending and working orders (or one of them), oldest first.

    Args:
        status (str | None): Optional single status code to filter by; must be
            ``"pending"`` or ``"working"`` when given. ``None`` returns both.

    Returns:
        list[dict]: JSON-ready order dicts as built by ``_with_items``,
        ordered by placement time, oldest first.

    Raises:
        KitchenError: If ``status`` is not one of the active statuses.
    """
    wanted = [status] if status else list(ACTIVE_STATUSES)
    if any(code not in ACTIVE_STATUSES for code in wanted):
        raise KitchenError("Filter by pending or working.")
    with customer_db.connect() as conn:
        rows = conn.execute(
            f"""SELECT {_ORDER_FIELDS} {_ORDER_JOINS}
            WHERE k.status_code = ANY(%s)
            ORDER BY o.OrderDate, o.OrderTime, k.order_id""",
            (wanted,),
        ).fetchall()
        return _with_items(conn, rows)


def today_orders(completed=False):
    """Return today's active or completed orders in the restaurant timezone.

    "Today" is measured against the database's current date, which follows the
    restaurant's configured timezone.

    Args:
        completed (bool): When ``True`` return today's finished orders;
            otherwise return today's pending and working orders.

    Returns:
        list[dict]: JSON-ready order dicts as built by ``_with_items``,
        ordered by placement time.
    """
    wanted = ["finished"] if completed else list(ACTIVE_STATUSES)
    with customer_db.connect() as conn:
        rows = conn.execute(
            f"""SELECT {_ORDER_FIELDS} {_ORDER_JOINS}
            WHERE o.OrderDate = CURRENT_DATE AND k.status_code = ANY(%s)
            ORDER BY o.OrderTime, k.order_id""",
            (wanted,),
        ).fetchall()
        return _with_items(conn, rows)


def recent_finished(minutes=15):
    """Return orders finished within the last few minutes, newest first.

    An order counts as finished at its ``kitchen_order.updated_at`` timestamp.

    Args:
        minutes (int): How far back from now to include finished orders.

    Returns:
        list[dict]: JSON-ready order dicts as built by ``_with_items``,
        ordered by most recently finished first.
    """
    with customer_db.connect() as conn:
        rows = conn.execute(
            f"""SELECT {_ORDER_FIELDS} {_ORDER_JOINS}
            WHERE k.status_code = 'finished'
              AND k.updated_at >= now() - make_interval(mins => %s)
            ORDER BY k.updated_at DESC, k.order_id DESC""",
            (minutes,),
        ).fetchall()
        return _with_items(conn, rows)


def order(order_id):
    """Return one tracked order, or raise OrderNotTracked.

    Args:
        order_id (int): The order ID to look up.

    Returns:
        dict: A JSON-ready order dict as built by ``_with_items``.

    Raises:
        OrderNotTracked: If the order has no kitchen status row.
    """
    with customer_db.connect() as conn:
        rows = conn.execute(
            f"SELECT {_ORDER_FIELDS} {_ORDER_JOINS} WHERE k.order_id = %s",
            (order_id,),
        ).fetchall()
        if not rows:
            raise OrderNotTracked(order_id)
        return _with_items(conn, rows)[0]


def set_status(order_id, status, *, expected_today_status=None):
    """Change an order's status and log it in one transaction; return the order.

    Locks the order's ``kitchen_order`` row, validates the transition against
    ``TRANSITIONS``, updates the row, and appends a ``kitchen_order_history``
    entry. Re-applying the current status is a no-op but still commits.

    Side effects:
        Writes to ``kitchen_order`` (status and timestamp) and inserts into
        ``kitchen_order_history`` when the status actually changes.

    Args:
        order_id (int): The order to update.
        status (str): The target status code; must be a key of ``TRANSITIONS``.
        expected_today_status (str | None): When given, require that the order
            was placed today and currently has this status, guarding against a
            stale kitchen board issuing a duplicate action.

    Returns:
        dict: The refreshed order as built by ``order``.

    Raises:
        KitchenError: If the status is unknown, the transition is not allowed,
            or the expected current status no longer matches.
        OrderNotTracked: If the order is untracked, or a current-day
            expectation is set and the order was not placed today.
    """
    if status not in TRANSITIONS:
        raise KitchenError("Unknown status.")
    with customer_db.connect() as conn:
        current = conn.execute(
            """SELECT k.status_code, o.OrderDate = CURRENT_DATE AS is_today
            FROM kitchen_order k JOIN Orders o ON o.OrderID = k.order_id
            WHERE k.order_id = %s FOR UPDATE OF k""",
            (order_id,),
        ).fetchone()
        if not current or (
            expected_today_status is not None and not current["is_today"]
        ):
            raise OrderNotTracked(order_id)
        if current["status_code"] != status:
            if (
                expected_today_status is not None
                and current["status_code"] != expected_today_status
            ):
                raise KitchenError(
                    "The order status changed. Check the board and try again."
                )
            if status not in TRANSITIONS[current["status_code"]]:
                raise KitchenError(
                    f"An order cannot go from {current['status_code']} to {status}."
                )
            conn.execute(
                """UPDATE kitchen_order SET status_code = %s, updated_at = now()
                WHERE order_id = %s""",
                (status, order_id),
            )
            conn.execute(
                """INSERT INTO kitchen_order_history (order_id, status_code)
                VALUES (%s, %s)""",
                (order_id, status),
            )
        conn.commit()
    return order(order_id)
