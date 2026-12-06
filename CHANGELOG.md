# Changelog

## Cashier rewards and shared order history

- Cashiers can attach a customer's rewards account by email, view its balance, and redeem points for a bowl, plate, or bigger plate at the register; extras stay charged, and the account detaches when the order completes.
- Redemption terms are re-validated inside the checkout transaction, and linked tickets are idempotent: a retried submission returns the original order instead of double-charging.
- Orders rang up by a cashier while an account is attached appear in the customer's Previous orders alongside web orders, labeled as in-store purchases.

## Manager menu editing, kitchen restock, and switch mode

- Managers can edit existing menu items (price, classification, and recipe) in place from the Menu page.
- Kitchen staff get their own restock report at `/kitchen/restock`, reusing the manager's low-inventory view.
- The cashier's switch-mode control now lists every page the signed-in staff member can open.

## Code documentation

- Added Google-style docstrings and JSDoc blocks covering every maintained Python module, class, and function and the browser scripts, generated the API site into `docs/api/` with pdoc and JSDoc, and published it (see README). `docs/regenerate-docs.sh` rebuilds the site.

## Manager accessibility

- Added accessible labels for inventory quantities and menu prices, meaningful table headers, first-level page headings, and a non-empty order dialog heading.
- Replaced the Reports page's self-links with labeled GET buttons that preserve report query parameters.

## Google customer email

- Added nullable `customer.email` storage for verified Google emails. New Google-linked customers save their email at sign-in, and returning linked customers refresh it on their next sign-in.

## Nutrition status columns

- Added `src/customer/migrations/003_boolean_allergen_statuses.sql` to convert existing text allergen and gluten-free statuses to Boolean and standardized the customer menu on Boolean flags.

## Style guide and repository formatting

- Extended the Project 1 conventions for every maintained source language and Markdown, and synchronized the root PDF with `STYLE-GUIDE.md`.
- Replaced the linter and commit-suspension policy with author and peer review; added `.editorconfig` for editor whitespace defaults.
- Applied formatting and documentation conventions across maintained code and project documents, including the source-file index and AI disclosure.
- Updated the Selenium scraper to use Python names and catch expected timeout failures explicitly. No database schema changes.

## Combined Flask web app: customer, cashier, and manager

- Added `src/app.py`, one Flask app serving customer ordering at `/`, a staff mode select at `/staff`, the cashier at `/cashier`, and PIN-protected manager pages at `/manager/...`. Run with `flask --app src.app run`; `flask --app src.customer.app run` still works.
- Added `src/staff`, a Flask port of the Java cashier and manager GUI: drink size picker, meal builder, ticket duplicate/edit meal, transactional checkout (same lock order as the Java cashier and customer checkout), inventory and menu editing, add/reactivate/discontinue, order history, and the sales, daily profit margin, usage, restock, and X-report reports.
- `src/customer/app.py` is now a blueprint; its CSRF check, security headers, and session settings apply to the whole app. The customer page footer links to `/staff`.
- Database connections now set the session timezone from `POS_TIMEZONE` (default `America/Chicago`) so web orders get the same local dates/times as Java orders; Neon defaults to UTC.
- New settings in `.env.example`: `MANAGER_PIN`, `POS_TIMEZONE`. No schema changes; the existing customer and unit-cost migrations are required.
- Added `src/staff/tests` (12 integration tests) and a root `requirements.txt`.

## Cashier item duplication, editable meals, and sales margins

- Cashiers can duplicate any selected ticket line, preserving meal selections; stock is re-validated for the copy.
- Cashiers can edit a bowl/plate on the ticket: remove components (down to one side and one entree) or add extra sides/entrees at their standalone prices. Totals update immediately and every component persists to `OrderItemSelection` at checkout; no schema change was needed.
- The manager Sales report now shows estimated profit and margin columns alongside revenue, using the `Inventory.UnitCost` estimates.
- Removed the unused Schedule placeholder tab from the manager window.

## Profit margin reporting and restock threshold fix

- Added `src/team-3-project-1/migrations/001_inventory_unit_costs.sql`: estimated `Inventory.UnitCost` column for cost-of-goods estimates. Apply to the Neon dev branch before running; production application happens at deploy time.
- Reports page: added a Daily Sales & Profit Margin report (revenue, estimated ingredient cost, estimated profit, and margin percent per day from order history), and the restock report now lists items at or below their minimum threshold.

## Customer ordering interface

- Added `src/customer`, a Flask customer ordering app with menu photos, meal choices, drink sizes, cart review, Google login, and guest ordering.
- Added transactional checkout against the existing POS tables, inventory validation/deduction, and duplicate request protection.
- Added `src/customer/migrations/001_customer_ordering.sql` for Google identity mappings and customer/guest order associations. Apply to dev before running; no hosted database changes were applied as part of this implementation.
- Added environment configuration, setup documentation, and PostgreSQL integration tests.
