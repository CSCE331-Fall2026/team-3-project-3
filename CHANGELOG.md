# Cashier item duplication, editable meals, and sales margins

- Cashiers can duplicate any selected ticket line, preserving meal selections; stock is re-validated for the copy.
- Cashiers can edit a bowl/plate on the ticket: remove components (down to one side and one entree) or add extra sides/entrees at their standalone prices. Totals update immediately and every component persists to `OrderItemSelection` at checkout; no schema change was needed.
- The manager Sales report now shows estimated profit and margin columns alongside revenue, using the `Inventory.UnitCost` estimates.
- Removed the unused Schedule placeholder tab from the manager window.

# Profit margin reporting and restock threshold fix

- Added `src/team-3-project-1/migrations/001_inventory_unit_costs.sql`: estimated `Inventory.UnitCost` column for cost-of-goods estimates. Apply to the Neon dev branch before running; production application happens at deploy time.
- Reports page: added a Daily Sales & Profit Margin report (revenue, estimated ingredient cost, estimated profit, and margin percent per day from order history), and the restock report now lists items at or below their minimum threshold.

# Customer ordering interface

- Added `src/customer`, a Flask customer ordering app with menu photos, meal choices, drink sizes, cart review, Google login, and guest ordering.
- Added transactional checkout against the existing POS tables, inventory validation/deduction, and duplicate request protection.
- Added `src/customer/migrations/001_customer_ordering.sql` for Google identity mappings and customer/guest order associations. Apply to dev before running; no hosted database changes were applied as part of this implementation.
- Added environment configuration, setup documentation, and PostgreSQL integration tests.
