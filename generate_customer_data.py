"""Generate SQL to insert 10 fictional customers into the customer table.

The printed script assigns IDs after the current maximum ``customer_id`` so
it can be re-run without colliding with existing rows. Names are fictional,
phones use the reserved 202-555-01xx range, and loyalty points are random.
The SQL is printed to standard output and is not executed; pipe it into a
database client to apply it.
"""

import random


CUSTOMER_COUNT = 10
FIRST_NAMES = (
    "Avery",
    "Cameron",
    "Drew",
    "Elliot",
    "Harper",
    "Jamie",
    "Jordan",
    "Kai",
    "Morgan",
    "Riley",
)
LAST_NAMES = (
    "Bennett",
    "Brooks",
    "Carter",
    "Diaz",
    "Ellis",
    "Foster",
    "Hayes",
    "Kim",
    "Morgan",
    "Reed",
)


def sql_string(value: str) -> str:
    """Escape a value as a SQL string literal.

    Args:
        value (str): The text to embed in generated SQL.

    Returns:
        str: The value wrapped in single quotes with embedded single quotes
        doubled, safe to concatenate into a SQL statement.
    """
    return "'" + value.replace("'", "''") + "'"


def main() -> None:
    """Print the generated customer SQL to standard output.

    Builds every first/last name combination, shuffles them, and emits one
    transaction inserting ``CUSTOMER_COUNT`` rows whose IDs continue after the
    table's current maximum. The statement is printed only; no database
    connection is opened.

    Side effects:
        Writes the SQL script to standard output.
    """
    names = [f"{first} {last}" for first in FIRST_NAMES for last in LAST_NAMES]
    random.shuffle(names)

    rows = []
    for offset, full_name in enumerate(names[:CUSTOMER_COUNT], start=1):
        phone = f"202-555-{1000 + offset:04d}"
        points = random.randint(0, 5000)
        rows.append(
            f"    ({offset}, {sql_string(phone)}, {points}, {sql_string(full_name)})"
        )

    print(
        "BEGIN;\n"
        "WITH current_id AS (\n"
        "    SELECT COALESCE(MAX(customer_id), 0) AS max_id FROM customer\n"
        "), new_customers (customer_offset, phone, points, full_name) AS (\n"
        "    VALUES\n" + ",\n".join(rows) + "\n)\n"
        "INSERT INTO customer (customer_id, phone, points, full_name)\n"
        "SELECT current_id.max_id + new_customers.customer_offset,\n"
        "       new_customers.phone, new_customers.points, "
        "new_customers.full_name\n"
        "FROM current_id CROSS JOIN new_customers;\n"
        "COMMIT;"
    )


if __name__ == "__main__":
    main()
