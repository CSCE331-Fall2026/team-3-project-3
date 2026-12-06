"""Print SQL to create the customer table; does not connect to a database.

Emits the ``customer`` table definition (integer primary key, phone,
non-negative loyalty points, and full name) to standard output for review or
for piping into a database client. This script only prints; it never opens a
connection.
"""


def main() -> None:
    """Print the generated customer SQL to standard output.

    Side effects:
        Writes the ``CREATE TABLE customer`` statement to standard output.
    """
    print(
        """CREATE TABLE customer (
    customer_id INTEGER PRIMARY KEY,
    phone VARCHAR(20) NOT NULL,
    points INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0),
    full_name VARCHAR(150) NOT NULL
);"""
    )


if __name__ == "__main__":
    main()
