"""Generate SQL to load menu nutrition facts from MenuItems.csv.

Reads the menu nutrition CSV and prints an idempotent SQL script to standard
output. The script creates and migrates the ``Nutritional_value`` table
(including allergen and gluten-free flags plus their source classification)
and upserts one row per menu item matched by name against ``MenuItem``. The
SQL is printed only; pipe it into a database client to apply it.
"""

import argparse
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path


CSV_COLUMNS = (
    ("portion_oz", "Portion"),
    ("calories", "Calories"),
    ("calories_from_fat", "Calories From Fat"),
    ("total_fat_g", "Total Fat"),
    ("saturated_fat_g", "Saturated Fat"),
    ("trans_fat_g", "Trans Fat"),
    ("cholesterol_mg", "Cholesterol"),
    ("sodium_mg", "Sodium"),
    ("total_carbs_g", "Total Carbs"),
    ("dietary_fiber_g", "Dietary Fiber"),
    ("sugars_g", "Sugars"),
    ("protein_g", "Protein"),
)
DATA_COLUMNS = (
    *(column for column, _ in CSV_COLUMNS),
    "dietary_fiber_is_less_than_1",
)
ALLERGEN_COLUMNS = (
    "is_eggs",
    "is_fish",
    "is_milk",
    "is_peanuts",
    "is_sesame",
    "is_shellfish",
    "is_soybeans",
    "is_tree_nuts",
    "is_wheat",
)
GLUTEN_FREE_COLUMN = "is_gluten_free"
STATUS_COLUMNS = (*ALLERGEN_COLUMNS, GLUTEN_FREE_COLUMN)
SOURCE_COLUMN = "allergen_data_source"
IMPORT_METADATA_COLUMNS = (SOURCE_COLUMN,)
ALLERGEN_FLAGS = {
    "CHOW MEIN": (False, False, False, False, True, False, True, False, True),
    "CHOW FUN": (False, False, True, False, False, False, True, False, True),
    "FRIED RICE": (True, False, False, False, True, False, True, False, True),
    "WHITE STEAMED RICE": (False, False, False, False, False, False, False, False, False),
    "QUINOA FRIED RICE": (True, False, False, False, True, False, True, False, True),
    "SUPER GREENS": (False, False, False, False, False, False, True, False, True),
    "EGGPLANT TOFU": (False, False, False, False, True, False, True, False, True),
    "SUPER GREENS (ENTREE)": (False, False, False, False, False, False, True, False, True),
    "BLACK PEPPER CHICKEN": (False, False, False, False, True, False, True, False, True),
    "KUNG PAO CHICKEN": (False, False, False, True, True, False, True, False, True),
    "GRILLED TERIYAKI CHICKEN": (False, False, False, False, True, False, True, False, True),
    "MUSHROOM CHICKEN": (False, False, False, False, True, False, True, False, True),
    "ORANGE CHICKEN": (True, False, False, False, True, False, True, False, True),
    "HONEY SESAME CHICKEN BREAST": (False, False, False, False, True, False, True, False, True),
    "STRING BEAN CHICKEN BREAST": (False, False, False, False, True, False, True, False, True),
    "SWEETFIRE CHICKEN BREAST": (False, False, False, False, False, False, False, False, True),
    "BEIJING BEEF": (False, False, True, False, False, False, True, False, True),
    "BROCCOLI BEEF": (False, False, False, False, True, False, True, False, True),
    "BLACK PEPPER SIRLOIN STEAK": (False, False, False, False, False, False, True, False, True),
    "HONEY WALNUT SHRIMP": (True, False, True, False, False, True, True, True, True),
    "CHICKEN EGG ROLL": (True, False, True, False, True, False, True, False, True),
    "CHICKEN POTSTICKER": (False, False, False, False, True, False, True, False, True),
    "CREAM CHEESE RANGOON": (True, False, True, False, False, False, False, False, True),
    "VEGETABLE SPRING ROLL": (False, False, False, False, True, False, True, False, True),
    "HOT & SOUR SOUP (CUP)": (True, False, False, False, True, False, True, False, True),
    "HOT & SOUR SOUP (BOWL)": (True, False, False, False, True, False, True, False, True),
    "TERIYAKI SAUCE": (False, False, False, False, True, False, True, False, True),
    "SWEET & SOUR SAUCE": (False, False, False, False, False, False, False, False, False),
    "CHILI SAUCE": (False, False, False, False, False, False, False, False, False),
    "SOY SAUCE": (False, False, False, False, False, False, True, False, True),
    "POTSTICKER SAUCE": (False, False, False, False, True, False, True, False, True),
    "HOT MUSTARD": (False, False, False, False, True, False, False, False, False),
    "FORTUNE COOKIES": (False, False, False, False, False, False, True, False, True),
    "TREE TOP APPLE CRISPS": (False, False, False, False, False, False, False, False, False),
}
ESTIMATED_ALLERGEN_FLAGS = {
    "HOT ORANGE CHICKEN": (True, False, False, False, True, False, True, False, True),
    "POTATO CHICKEN": (False, False, False, False, True, False, True, False, True),
    "TERIYAKI CHICKEN": (False, False, False, False, True, False, True, False, True),
    "SWEET & SOUR CHICKEN BREAST": (True, False, False, False, False, False, False, False, True),
    "STEAMED GINGER FISH": (False, True, False, False, True, False, True, False, True),
    "WOK-FIRED SHRIMP": (False, False, False, False, True, True, True, False, True),
    "APPLE PIE ROLL": (False, False, True, False, False, False, True, False, True),
    "BOWL": (False,) * len(ALLERGEN_COLUMNS),
    "PLATE": (False,) * len(ALLERGEN_COLUMNS),
    "BIGGER PLATE": (False,) * len(ALLERGEN_COLUMNS),
}


def sql_string(value: str) -> str:
    """Escape a value as a SQL string literal.

    Args:
        value (str): The text to embed in generated SQL.

    Returns:
        str: The value wrapped in single quotes with embedded single quotes
        doubled, safe to concatenate into a SQL statement.
    """
    return "'" + value.replace("'", "''") + "'"


def numeric_value(value: str, menu_item: str, column: str) -> str:
    """Return a validated numeric SQL literal or NULL for a blank CSV cell.

    Args:
        value (str): The raw CSV cell text; whitespace is stripped and a blank
            cell becomes SQL ``NULL``.
        menu_item (str): The menu item name the value belongs to, used only
            in error messages.
        column (str): The source CSV column name, used only in error messages.

    Returns:
        str: ``"NULL"`` for a blank cell, otherwise the decimal rendered in
        fixed-point notation (no exponent) for embedding in SQL.

    Raises:
        ValueError: If the cell is not a finite decimal number.
    """
    value = value.strip()
    if not value:
        return "NULL"
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(
            f"Invalid {column} value {value!r} for menu item {menu_item!r}"
        ) from exc
    if not number.is_finite():
        raise ValueError(
            f"Invalid {column} value {value!r} for menu item {menu_item!r}"
        )
    return format(number, "f")


def allergen_key(menu_item: str) -> str:
    """Map exact CSV item names to Panda's allergen table names.

    Normalizes a CSV menu item name (uppercase, strips ``*`` and ``®`` marks,
    rewrites cub-meal suffixes) and applies a small alias table for items
    whose CSV names differ from the names used in the allergen flag tables.

    Args:
        menu_item (str): The menu item name exactly as it appears in the CSV.

    Returns:
        str: The normalized name to look up in ``ALLERGEN_FLAGS`` or
        ``ESTIMATED_ALLERGEN_FLAGS``.
    """
    name = menu_item.upper().strip()
    name = name.replace("*", "").replace("®", "").strip()
    if name.endswith(" - CUB MEAL ENTREE"):
        name = name.removesuffix(" - CUB MEAL ENTREE") + " ENTREE"
    elif name.endswith(" - CUB MEAL"):
        name = name.removesuffix(" - CUB MEAL")
    aliases = {
        "CHICKEN EGG ROLL (1 ROLL)": "CHICKEN EGG ROLL",
        "CHICKEN POTSTICKER (3 PCS)": "CHICKEN POTSTICKER",
        "CREAM CHEESE RANGOON (3 PCS)": "CREAM CHEESE RANGOON",
        "VEGETABLE SPRING ROLL (2 ROLLS)": "VEGETABLE SPRING ROLL",
        "HOT & SOUR SOUP - CUP": "HOT & SOUR SOUP (CUP)",
        "HOT & SOUR SOUP - BOWL": "HOT & SOUR SOUP (BOWL)",
        "SUPER GREENS ENTREE": "SUPER GREENS (ENTREE)",
        "FORTUNE COOKIE": "FORTUNE COOKIES",
    }
    return aliases.get(name, name)


def status_values(menu_item: str) -> tuple[tuple[bool, ...], str]:
    """Return allergen/gluten booleans plus their source classification.

    Resolves the nine allergen flags from Panda's official table when the
    item is listed there under its own (unaliased) name, otherwise from the
    project-estimated table, by combining component items for cub meals, or
    from an all-False default for drinks and unlisted items. Cub-meal flags
    are the OR of their components' flags.

    Args:
        menu_item (str): The menu item name exactly as it appears in the CSV.

    Returns:
        tuple: A pair ``(flags, source)`` where ``flags`` is a tuple of ten
        booleans — the nine allergen flags in ``ALLERGEN_COLUMNS`` order
        followed by ``is_gluten_free`` (the inverse of the wheat flag) — and
        ``source`` is ``"PANDA_OFFICIAL_PLUS_ESTIMATES"`` for officially
        listed items or ``"PROJECT_ESTIMATE"`` for everything else.
    """
    key = allergen_key(menu_item)
    if key in ALLERGEN_FLAGS:
        flags = ALLERGEN_FLAGS[key]
        estimated = key != menu_item.upper().replace("*", "").replace("®", "").strip()
    elif key in ESTIMATED_ALLERGEN_FLAGS:
        flags = ESTIMATED_ALLERGEN_FLAGS[key]
        estimated = True
    elif "CUB MEAL (" in menu_item.upper():
        menu_name = menu_item.upper()
        flags = [False] * len(ALLERGEN_COLUMNS)
        components = {
            "WHITE RICE": "WHITE STEAMED RICE",
            "SUPER GREENS": "SUPER GREENS",
            "BROCCOLI BEEF": "BROCCOLI BEEF",
            "CHOW MEIN": "CHOW MEIN",
            "GRILLED TERIYAKI CHICKEN": "GRILLED TERIYAKI CHICKEN",
            "ORANGE CHICKEN": "ORANGE CHICKEN",
            "APPLE CRISPS": "TREE TOP APPLE CRISPS",
        }
        for component, component_key in components.items():
            if component in menu_name:
                component_flags = ALLERGEN_FLAGS.get(component_key)
                if component_flags:
                    flags = [old or new for old, new in zip(flags, component_flags)]
        flags = tuple(flags)
        estimated = True
    elif " CUB MEAL" in menu_item.upper():
        base_name = key.split(" (", maxsplit=1)[0]
        flags = ALLERGEN_FLAGS.get(base_name, ESTIMATED_ALLERGEN_FLAGS.get(base_name))
        estimated = True
        if flags is None:
            flags = (False,) * len(ALLERGEN_COLUMNS)
    else:
        # Drinks and unlisted items receive demo-only estimates, not verified claims.
        flags = (False,) * len(ALLERGEN_COLUMNS)
        estimated = True

    if estimated:
        source = "PROJECT_ESTIMATE"
    else:
        source = "PANDA_OFFICIAL_PLUS_ESTIMATES"
    return (*flags, not flags[-1]), source


def read_rows(csv_path: Path) -> list[tuple[str, ...]]:
    """Read nutrition data while retaining the CSV's less-than-one fiber value.

    A fiber value of ``<1`` is stored as SQL ``NULL`` with the
    ``dietary_fiber_is_less_than_1`` flag set to ``TRUE``, preserving the
    distinction the CSV makes. Allergen and gluten-free flags and their source
    classification are appended per row via ``status_values``.

    Args:
        csv_path (Path): Path to the menu nutrition CSV, expected to have a
            ``Menu Item`` column plus every source column in ``CSV_COLUMNS``.
            A UTF-8 byte-order mark is tolerated.

    Returns:
        list[tuple[str, ...]]: One tuple per CSV row, each holding SQL
        literals ready to embed in a VALUES clause: the quoted menu item name,
        the numeric columns, the fiber flag, the status columns, and the
        quoted source classification.

    Raises:
        ValueError: If required columns are missing, a menu item name is
            blank or duplicated, or a numeric cell fails validation.
    """
    rows = []
    seen_names = set()
    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        required_columns = {"Menu Item", *(source for _, source in CSV_COLUMNS)}
        missing_columns = required_columns - set(reader.fieldnames or ())
        if missing_columns:
            raise ValueError(
                f"{csv_path} is missing CSV columns: {', '.join(sorted(missing_columns))}"
            )

        for line_number, row in enumerate(reader, start=2):
            menu_item = (row.get("Menu Item") or "").strip()
            if not menu_item:
                raise ValueError(f"{csv_path}:{line_number}: menu item name is blank")
            if menu_item in seen_names:
                raise ValueError(
                    f"{csv_path}:{line_number}: duplicate menu item {menu_item!r}"
                )
            seen_names.add(menu_item)

            values = [sql_string(menu_item)]
            fiber_is_less_than_1 = False
            for column, source in CSV_COLUMNS:
                value = (row.get(source) or "").strip()
                if column == "dietary_fiber_g" and value == "<1":
                    values.append("NULL")
                    fiber_is_less_than_1 = True
                else:
                    values.append(numeric_value(value, menu_item, source))
            values.append("TRUE" if fiber_is_less_than_1 else "FALSE")
            statuses, source = status_values(menu_item)
            values.extend("TRUE" if status else "FALSE" for status in statuses)
            values.append(sql_string(source))
            rows.append(tuple(values))
    return rows


def generate_sql(rows: list[tuple[str, ...]]) -> str:
    """Render an idempotent SQL import for nutrition data.

    The generated transaction creates the ``Nutritional_value`` table if
    needed, migrates older schemas in place (renaming the former shellfish
    column, converting legacy text status columns to booleans, backfilling the
    menu item name and source columns), loads the CSV values into a temporary
    table, rejects ambiguous menu names, warns about unmatched names, and
    upserts the rows matched against ``MenuItem`` by name.

    Args:
        rows (list[tuple[str, ...]]): Row tuples as produced by
            ``read_rows``.

    Returns:
        str: The complete SQL script, wrapped in a single transaction.

    Raises:
        ValueError: If ``rows`` is empty.
    """
    if not rows:
        raise ValueError("The menu CSV contains no data rows.")

    values = ",\n".join(f"    ({', '.join(row)})" for row in rows)
    column_types = {
        "menuitemname": "TEXT",
        "dietary_fiber_is_less_than_1": "BOOLEAN",
        **{column: "BOOLEAN" for column in STATUS_COLUMNS},
        SOURCE_COLUMN: "TEXT",
    }
    temp_columns = ",\n".join(
        f"    {column} {column_types.get(column, 'NUMERIC')}"
        for column in ("menuitemname", *DATA_COLUMNS, *STATUS_COLUMNS, SOURCE_COLUMN)
    )
    import_columns = (*DATA_COLUMNS, *STATUS_COLUMNS, *IMPORT_METADATA_COLUMNS)
    data_columns = ", ".join(import_columns)
    updates = ",\n".join(
        [
            *(f"    {column} = EXCLUDED.{column}" for column in DATA_COLUMNS),
            *(f"    {column} = EXCLUDED.{column}" for column in STATUS_COLUMNS),
            *(
                f"    {column} = EXCLUDED.{column}"
                for column in IMPORT_METADATA_COLUMNS
            ),
        ]
    )
    selected_columns = ", ".join(f"imported.{column}" for column in import_columns)
    status_migrations_parts = []
    for column in STATUS_COLUMNS:
        is_gluten_status = column == GLUTEN_FREE_COLUMN
        true_values = (
            "''YES'', ''ESTIMATED_YES'', ''TRUE'', ''CONTAINS'', ''ESTIMATED_CONTAINS''"
            if is_gluten_status
            else "''TRUE'', ''CONTAINS'', ''ESTIMATED_CONTAINS''"
        )
        false_values = (
            "''NO'', ''ESTIMATED_NO'', ''FALSE'', ''DOES_NOT_CONTAIN'', "
            "''ESTIMATED_DOES_NOT_CONTAIN''"
            if is_gluten_status
            else "''FALSE'', ''DOES_NOT_CONTAIN'', ''ESTIMATED_DOES_NOT_CONTAIN''"
        )
        fallback = "FALSE"
        status_migrations_parts.append(
            "ALTER TABLE Nutritional_value\n"
            f"    ADD COLUMN IF NOT EXISTS {column} BOOLEAN;\n"
            "DO $$\n"
            "BEGIN\n"
            "    IF EXISTS (\n"
            "        SELECT 1 FROM information_schema.columns\n"
            "        WHERE table_schema = current_schema()\n"
            "          AND table_name = 'nutritional_value'\n"
            f"          AND column_name = '{column}'\n"
            "          AND data_type <> 'boolean'\n"
            "    ) THEN\n"
            f"        ALTER TABLE Nutritional_value ALTER COLUMN {column} DROP DEFAULT;\n"
            "        EXECUTE 'ALTER TABLE Nutritional_value ALTER COLUMN "
            f"{column} TYPE BOOLEAN USING CASE WHEN UPPER({column}::text) "
            f"IN ({true_values}) THEN TRUE WHEN UPPER({column}::text) "
            f"IN ({false_values}) THEN FALSE ELSE FALSE END';\n"
            "    END IF;\n"
            "END $$;\n"
            "UPDATE Nutritional_value SET "
            f"{column} = {fallback} WHERE {column} IS NULL;\n"
            "ALTER TABLE Nutritional_value\n"
            f"    ALTER COLUMN {column} SET DEFAULT {fallback},\n"
            f"    ALTER COLUMN {column} SET NOT NULL;\n"
        )
    status_migrations = "".join(status_migrations_parts)
    status_definitions = ",\n".join(
        f"    {column} BOOLEAN NOT NULL DEFAULT FALSE"
        for column in STATUS_COLUMNS
    )
    source_migration = (
        "ALTER TABLE Nutritional_value\n"
        f"    ADD COLUMN IF NOT EXISTS {SOURCE_COLUMN} TEXT "
        "NOT NULL DEFAULT 'PROJECT_ESTIMATE';\n"
        "UPDATE Nutritional_value SET "
        f"{SOURCE_COLUMN} = 'PROJECT_ESTIMATE' WHERE {SOURCE_COLUMN} IS NULL;\n"
        "ALTER TABLE Nutritional_value\n"
        f"    ALTER COLUMN {SOURCE_COLUMN} SET DEFAULT 'PROJECT_ESTIMATE',\n"
        f"    ALTER COLUMN {SOURCE_COLUMN} SET NOT NULL;\n"
    )
    return (
        "-- Allergen source: https://www.pandaexpress.com/nutritioninformation (checked 2026-11-17).\n"
        "-- allergen_data_source distinguishes Panda's official labels from project estimates.\n"
        "-- Boolean allergen and gluten-free values include estimates where flagged by allergen_data_source.\n"
        "-- Panda warns shared preparation may expose any item to allergens and cannot guarantee an item is allergen-free.\n"
        "-- Generated by generate_nutritional_value.py.\n"
        "BEGIN;\n"
        "CREATE TABLE IF NOT EXISTS Nutritional_value (\n"
        "    menuitemid INTEGER PRIMARY KEY REFERENCES MenuItem (MenuItemID) "
        "ON UPDATE CASCADE ON DELETE CASCADE,\n"
        "    menuitemname TEXT NOT NULL,\n"
        "    portion_oz NUMERIC(10, 2),\n"
        "    calories NUMERIC(10, 2),\n"
        "    calories_from_fat NUMERIC(10, 2),\n"
        "    total_fat_g NUMERIC(10, 2),\n"
        "    saturated_fat_g NUMERIC(10, 2),\n"
        "    trans_fat_g NUMERIC(10, 2),\n"
        "    cholesterol_mg NUMERIC(10, 2),\n"
        "    sodium_mg NUMERIC(10, 2),\n"
        "    total_carbs_g NUMERIC(10, 2),\n"
        "    dietary_fiber_g NUMERIC(10, 2),\n"
        "    dietary_fiber_is_less_than_1 BOOLEAN NOT NULL DEFAULT FALSE,\n"
        "    sugars_g NUMERIC(10, 2),\n"
        "    protein_g NUMERIC(10, 2),\n"
        f"{status_definitions}\n"
        ");\n"
        "DO $$\n"
        "BEGIN\n"
        "    IF EXISTS (\n"
        "        SELECT 1 FROM information_schema.columns\n"
        "        WHERE table_schema = current_schema()\n"
        "          AND table_name = 'nutritional_value'\n"
        "          AND column_name = 'is_crustacean_shellfish'\n"
        "    ) AND NOT EXISTS (\n"
        "        SELECT 1 FROM information_schema.columns\n"
        "        WHERE table_schema = current_schema()\n"
        "          AND table_name = 'nutritional_value'\n"
        "          AND column_name = 'is_shellfish'\n"
        "    ) THEN\n"
        "        ALTER TABLE Nutritional_value\n"
        "            RENAME COLUMN is_crustacean_shellfish TO is_shellfish;\n"
        "    END IF;\n"
        "END $$;\n"
        + status_migrations
        + source_migration
        + "ALTER TABLE Nutritional_value\n"
        "    ADD COLUMN IF NOT EXISTS menuitemname TEXT;\n"
        "UPDATE Nutritional_value AS nutrition\n"
        "SET menuitemname = menu.MenuItemName\n"
        "FROM MenuItem AS menu\n"
        "WHERE menu.MenuItemID = nutrition.menuitemid\n"
        "  AND nutrition.menuitemname IS DISTINCT FROM menu.MenuItemName;\n"
        "INSERT INTO Nutritional_value (menuitemid, menuitemname)\n"
        "SELECT menu.MenuItemID, menu.MenuItemName\n"
        "FROM MenuItem AS menu\n"
        "ON CONFLICT (menuitemid) DO UPDATE SET\n"
        "    menuitemname = EXCLUDED.menuitemname;\n"
        "ALTER TABLE Nutritional_value\n"
        "    ALTER COLUMN menuitemname SET NOT NULL;\n"
        "CREATE TEMP TABLE nutritional_value_import (\n"
        f"{temp_columns}\n"
        ") ON COMMIT DROP;\n"
        "INSERT INTO nutritional_value_import (menuitemname, "
        f"{data_columns})\n"
        f"VALUES\n{values};\n"
        "DO $$\n"
        "DECLARE\n"
        "    missing_names TEXT;\n"
        "    duplicate_names TEXT;\n"
        "BEGIN\n"
        "    SELECT string_agg(imported.menuitemname, ', ' ORDER BY imported.menuitemname)\n"
        "    INTO missing_names\n"
        "    FROM nutritional_value_import AS imported\n"
        "    WHERE NOT EXISTS (\n"
        "        SELECT 1 FROM MenuItem AS menu\n"
        "        WHERE menu.MenuItemName = imported.menuitemname\n"
        "    );\n"
        "    SELECT string_agg(matches.menuitemname, ', ' ORDER BY matches.menuitemname)\n"
        "    INTO duplicate_names\n"
        "    FROM (\n"
        "        SELECT imported.menuitemname\n"
        "        FROM nutritional_value_import AS imported\n"
        "        JOIN MenuItem AS menu ON menu.MenuItemName = imported.menuitemname\n"
        "        GROUP BY imported.menuitemname\n"
        "        HAVING COUNT(menu.MenuItemID) > 1\n"
        "    ) AS matches;\n"
        "    IF duplicate_names IS NOT NULL THEN\n"
        "        RAISE EXCEPTION 'Menu names matching multiple MenuItem rows: %',\n"
        "            duplicate_names;\n"
        "    END IF;\n"
        "    IF missing_names IS NOT NULL THEN\n"
        "        RAISE NOTICE 'Skipping CSV menu names not found in MenuItem: %',\n"
        "            missing_names;\n"
        "    END IF;\n"
        "END $$;\n"
        "INSERT INTO Nutritional_value (menuitemid, menuitemname, "
        f"{data_columns})\n"
        f"SELECT menu.MenuItemID, menu.MenuItemName, {selected_columns}\n"
        "FROM nutritional_value_import AS imported\n"
        "JOIN MenuItem AS menu ON menu.MenuItemName = imported.menuitemname\n"
        "ON CONFLICT (menuitemid) DO UPDATE SET\n"
        f"{updates};\n"
        "COMMIT;\n"
    )


def main() -> None:
    """Print generated SQL to standard output.

    Parses the optional ``csv_file`` argument (defaulting to ``MenuItems.csv``
    beside this script), reads its rows, and prints the import script. The
    SQL is printed only; no database connection is opened.

    Side effects:
        Writes the SQL script to standard output.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "csv_file",
        nargs="?",
        type=Path,
        default=Path(__file__).with_name("MenuItems.csv"),
        help="menu nutrition CSV (default: MenuItems.csv beside this script)",
    )
    args = parser.parse_args()
    print(generate_sql(read_rows(args.csv_file)), end="")


if __name__ == "__main__":
    main()
