# AI Use Disclosure

## Code documentation site (Copilot CLI)

At the user's request, Copilot CLI expanded every module, class, and function docstring across the maintained Python sources to Google style (purpose, parameters, return values, raised errors, and side effects) and added JSDoc file overviews and per-function blocks to `customer.js` and `staff.js`. It added `docs/regenerate-docs.sh`, which rebuilds the API site into `docs/api/` with pdoc (Python) and the jsdoc npm package (browser scripts), and published the site with GitHub Pages. Only comments and docstrings were changed; the user verified edits were documentation-only via compile checks and an AST docstring-coverage scan, and no secrets appear in the generated site. Copilot CLI later extended the same documentation to the cashier rewards redemption and shared order-history commits.

## Sprint 3 retrospective wording (Copilot CLI)

At the user's request, Copilot CLI rephrased the sprint 3 retrospective bullets in `sprint-materials/sprint3-meetings.md`, keeping the team's sentiments and attributions, and replaced outdated items (Neon migration, image collection, the sprint 1 story swap) with sprint 3 events drawn from the meeting notes, commit history, and the issue tracker. The user reviewed and edited the result before committing.

## Manager accessibility changes (Copilot in VS Code)

At the user's request, Copilot in VS Code updated the manager Inventory, Menu, Order History, and Reports templates to address the WAVE findings shown by the user. Changes include accessible names for editable quantity and price fields, non-empty table headers, first-level page headings, a non-empty order dialog heading, and labeled GET buttons in Reports that preserve query parameters. Copilot added focused template assertions. The user manually checked all four manager pages and confirmed the inventory/report behavior. The attempted staff test run skipped all 18 tests because no disposable test database was configured; template rendering and Git whitespace checks passed.

## Google customer email storage (Copilot in VS Code)

At the user's request, Copilot in VS Code updated the Google sign-in callback and customer database helper to save the verified Google email in the nullable `customer.email` column. New Google-linked accounts save the email at first sign-in, and returning linked accounts refresh it on subsequent verified sign-ins. Existing customer records without a Google identity are not automatically claimed. Copilot added the idempotent `004_customer_email.sql` migration and a callback test for storing and refreshing the email.

The user had already added the nullable column directly in the production Neon database. Copilot did not connect to or modify a hosted database. A test run reported one pass and 54 skips because the disposable test database was not configured, so the email integration test was not executed. Git whitespace checks passed.

## Menu nutrition and allergen data (Copilot)

At the user's request, Copilot updated `generate_nutritional_value.py` to generate SQL that creates and populates a `Nutritional_value` table keyed to `MenuItem.MenuItemID` from `MenuItems.csv`. It stores each linked `MenuItemName` in the nutrition row and seeds a row for every current `MenuItem`. Allergen and gluten-free fields are Boolean; `allergen_data_source` identifies rows with project estimates versus Panda Express's official nutrition/allergen labels (https://www.pandaexpress.com/nutritioninformation, checked November 17, 2026). Estimates reuse base-item labels for smaller "CUB MEAL" portions, combine listed components for combo meals, and infer remaining items (including regional beverages) from their menu category and likely ingredients. Unlisted database items default to estimated no-allergen and gluten-free statuses. Estimates are for a class demo only, are not verified ingredient claims, and must never be used for allergy or gluten-safety decisions. Panda warns shared preparation may expose any item to allergens and cannot guarantee an item is allergen-free. The generated SQL migrates existing text status columns to Boolean values and fills prior NULL/UNKNOWN statuses with false; status fields are non-null after migration. Nutrition measurements not available in the CSV may still be NULL. The table preserves the CSV's `<1` dietary-fiber value with a separate marker. The generator resolves CSV names to menu IDs, reports CSV names absent from the database, and rejects duplicate matches. The generated SQL was validated locally but was not run against a database.

## Tool

OpenAI Codex and Anthropic Claude were used as coding assistants during this work. Each section names the tool used.

## Image filenames

- Inspected the images in `pandaimages/` and renamed them using menu item names from `src/team-3-project-1/MenuItems.csv` where matches were available.
- Used descriptive filenames for additional products and shared base names for drink size variants.
- Incorporated user-provided drink identifications for Mango Guava Tea, Peach Lychee Refresher, Pomegranate Pineapple Lemonade, and Watermelon Mango Refresher.
- Changed filenames only; the image contents were not generated or altered by AI. Names were checked against the repository's menu data, not a live database connection.

## Sauce image matching and image accessibility (Codex)

At the user's request, OpenAI Codex renamed the user-provided `SoySauce.png` and `PotstickerSauce.png` assets to `SOY SAUCE.png` and `POTSTICKER SAUCE.png`. Codex inspected the supplied images and confirmed that the configured PostgreSQL database contains active menu items with those exact names (IDs 38 and 37). The existing menu API resolves photos from database menu names and local filenames, so no database rows or schema needed modification. The supplied image contents were not generated or altered by Codex.

Codex updated the shared JavaScript photo helper with descriptions of the two sauce packets and a menu-name description for all other menu and meal-choice images, and documented the filename matching behavior. The welcome image already has descriptive alt text. Codex used the Neon Postgres and parent Neon skills for database workflow guidance.

Verification: the menu API returned both renamed files using the configured database, and both image routes returned HTTP 200 with PNG content types. A JavaScript helper check confirmed nonempty alt text for all 76 local photo assets, and an HTML audit found nonempty alt attributes on every image tag across 48 HTML files. JavaScript syntax and Git whitespace checks passed. These checks address image text alternatives; they do not establish full accessibility compliance or replace screen-reader and browser testing. Nothing was deployed.

## Customer ordering interface

At the user's request, Codex generated the separate `src/customer/` Flask application, including:

- HTML, CSS, and JavaScript for the photo menu, meal builder, drink sizes, cart, order review, and confirmation.
- PostgreSQL access for menu data, prices, availability, order storage, and inventory deductions.
- Google OpenID Connect login, guest sessions, account association, and checkout retry protection.
- A database migration for Google identity mappings and customer/guest order associations.
- Setup documentation, dependency declarations, environment configuration examples, and related README, changelog, and ignore-file updates.
- Automated integration tests covering ordering, inventory, concurrent checkout, retries, account association, and mocked authentication callbacks.

Codex consulted the existing Java cashier implementation and repository database documentation to align the new interface with the existing POS schema. It also consulted [Authlib's Flask documentation](https://docs.authlib.org/en/latest/oauth2/client/web/flask.html) and [Psycopg's transaction documentation](https://www.psycopg.org/psycopg3/docs/basic/transactions.html), and used the Sites and Neon skills as workflow guidance.

## Customer order history and reordering

At the user's request, OpenAI Codex extended the customer application to let signed-in customers view their account's web orders from the past calendar month and reorder them. Codex generated the account-scoped history and reorder endpoints, database queries, previous-orders dialog, cart restoration with replacement confirmation, and setup documentation updates. Reorders preserve quantities and meal selections, validate current prices and availability, and require normal checkout review. The existing Google login already creates an account on the first verified sign-in; Codex clarified this in the sign-in interface.

Codex used the Neon Postgres and parent Neon skills as database workflow guidance and added integration tests for login requirements, account isolation, expired orders, empty history, ordering by date, preserved selections, updated prices, and unavailable items. All 25 customer integration tests passed against an isolated local PostgreSQL database. JavaScript syntax and Git whitespace checks also passed. Live Google authorization and visual browser testing were not performed for this extension, and no hosted migration or deployment was performed.

## Cashier duplication, editable meals, and sales margins

At the user's request, OpenAI Codex extended the Java POS application (`src/team-3-project-1`):

- Ticket-line duplication in the cashier GUI: any selected line (including customized meals) can be copied as a new line, with stock re-validated.
- Bowl/plate editing in the cashier GUI: components can be removed (keeping at least one side and one entree) and extra sides/entrees added at their standalone prices, with the meal price shown live in the dialog and the order total updating on save. All components persist through the existing `OrderItemSelection` rows.
- Estimated profit and margin columns added to the manager Sales report, complementing the daily profit margin quadrant, and the unused Schedule placeholder tab was removed from the manager window.

Codex compiled the GUI with `javac` and validated the margin query against a scratch PostgreSQL instance, including orders with duplicated meal components. Visual testing against the live dev database remains with the team.

## Profit margin reports and restock threshold

At the user's request, OpenAI Codex implemented the Sprint 1 restock report and profit margin stories in the Java POS application (`src/team-3-project-1`):

- Created `src/team-3-project-1/migrations/001_inventory_unit_costs.sql` with an estimated `Inventory.UnitCost` column for cost-of-goods estimates.
- Added a Daily Sales & Profit Margin report quadrant (per-day revenue, estimated ingredient cost, estimated profit, margin percent) and fixed the restock report to include items exactly at their threshold.

An accompanying cashier schedule feature (employee/shift tables, schedule views, and a staff PIN login) was prototyped and then fully removed at the user's request, including dropping its tables from the dev database.

Codex compiled the full Java GUI with `javac` and validated the migration, its re-run safety, and every new SQL query and DAO method against a scratch local PostgreSQL instance loaded with stand-in POS tables and exercised over JDBC. The migration has not been applied to the hosted Neon database, and the Swing interfaces were not exercised visually or against live data; human verification on the dev branch remains necessary.

## Combined web app and web cashier/manager (Claude)

At JP Roque's request, Anthropic Claude ported the Java Swing cashier and manager GUI (`src/team-3-project-1/gui`) to Flask and merged it with the customer app into one application:

- Generated `src/app.py` (combined app factory), `src/staff/` (database layer, routes, templates, CSS, JavaScript), and `src/staff/tests/test_staff.py`.
- Converted `src/customer/app.py` into a blueprint without changing its routes or behavior, updated three `url_for` calls in its template, and added a footer link to the staff pages.
- Added a session timezone setting to `src/customer/db.py` `connect()` so web orders store local restaurant dates like the Java JDBC client.
- Ported the newer Java features (ticket duplication, meal editing with extra-component pricing, profit/margin reports, restock at threshold) by reading the Java sources in this repository.
- Updated README files, `.env.example`, `CHANGELOG.md`, and this file.

Claude ran the existing 25 customer integration tests and 12 new staff integration tests against an isolated local PostgreSQL database (all passed), and exercised the cashier, meal editor, checkout, manager pages, reports, and order-history dialog in a headless browser against local sample data, checking for Content-Security-Policy and console errors. It was not run against the Neon dev branch, Google login was not exercised, and nothing was deployed. Human review and testing on the dev branch remain necessary.

## Verification and limitations

For the initial customer ordering implementation, Codex ran 21 integration tests successfully against an isolated temporary PostgreSQL database, checked JavaScript syntax, compiled the Python files, and checked for whitespace errors. The tests included simulated write failures, concurrent orders, and duplicate checkout requests.

No hosted Neon database migration or deployment was performed. Real Google authorization and visual browser testing were not completed. The application requires database configuration, the included migration, a session secret, and Google OAuth credentials for account login. Human review and testing against the configured development environment remain necessary; the automated checks do not establish production readiness.

## Repository style guide and formatting (Codex)

At the user's request, OpenAI Codex used the Project 1 style guide as the starting point for `STYLE-GUIDE.md` and the root `Style Guide.pdf`, then extended the rules for Python, JavaScript, CSS, HTML/Jinja, SQL, configuration, and Markdown. Codex consulted [PEP 8](https://peps.python.org/pep-0008/), [PEP 257](https://peps.python.org/pep-0257/), and [MDN's JavaScript conventions](https://developer.mozilla.org/en-US/docs/MDN/Writing_guidelines/Code_style_guide/JavaScript). The guide uses Python `snake_case`, retains compatible external identifiers, allows descriptive inline callbacks, and replaces the original linter/commit-suspension policy with author and peer review. No linter or automated lint gate was added.

Codex applied formatting and documentation conventions across maintained source files and project Markdown, added missing file/function/macro descriptions, updated the source-file index, and added `.editorconfig` whitespace defaults. The standalone Selenium scraper's local names were changed to Python conventions, and its bare exception handler was narrowed to Selenium's timeout exception. The staff test helper was also updated to allow line breaks between flash-message attributes when reading rendered HTML. The historical Project 1 PDF, generated Javadoc, third-party skills/dependencies, binaries, and data/image assets were excluded. The temporary style-audit document was removed after resolving its rule gaps.

One-time tools included pypdf for the original PDF, ReportLab for the updated PDF, Ruff's formatter for Python, clang-format for Java/C++, jsbeautifier/cssbeautifier for browser assets, djLint's formatter for Jinja, sqlparse for SQL spacing, and mdformat for Markdown. These tools were installed in a temporary environment; they are not application dependencies or required lint infrastructure.

Verification: all 39 customer/staff integration tests passed against an isolated local PostgreSQL database; JavaScript syntax checks, Java compilation, C++ syntax checks, template compilation, source-token/AST comparisons, PDF text checks, and Git whitespace checks were performed. Formatting retained application behavior, apart from the explicitly described scraper exception handling and whitespace-tolerant test helper. No hosted database changes or deployment were performed. Live Google authorization and visual browser testing were not performed for this cleanup.

## Kitchen staff order board (Codex)

At the user's request, OpenAI Codex added a standalone Kitchen page to the Staff menu. Codex implemented the kitchen PIN form, the Ordered and In progress columns, the Completed orders view, and the forms that advance tickets. It reused the existing kitchen status migration and added restaurant-date filtering for the board and its status changes. Codex consulted the Neon and Neon Postgres skills and documented the kitchen setup in the README.

Codex added an integration test for kitchen access, meal quantities, status changes, and exclusion of prior-day orders. All 51 integration tests passed against disposable local PostgreSQL. The hosted database and deployment were untouched, and the UI was verified through Flask responses without visual browser testing.

## Customer nutrition and allergen information (Codex)

At the user's request, OpenAI Codex connected the customer menu to the existing `Nutritional_value` table, prepared compact copies of the supplied allergen icons, and added item nutrition dialogs and live meal totals. The estimates use the listed serving for each selected portion, including repeated choices and extras. The interface flags project-estimated allergen data and marks missing nutrition values as unavailable.

Codex consulted the Neon and Neon Postgres skills for the database workflow and checked the shared-equipment wording against [Panda Express nutrition and allergen information](https://www.pandaexpress.com/nutritioninformation).

All 52 integration tests passed against disposable local PostgreSQL, including a test that runs the existing nutrition import. Codex checked JavaScript syntax and exercised the meal calculations for repeated portions, missing values, and fiber ranges. Visual browser testing and deployment were outside this verification.

In a follow-up, Codex removed the customer-facing messages about incomplete or project-estimated allergen data. The shared-equipment notice remains visible.

Codex moved labeled allergen icons directly below photos on menu cards and meal choices. The photo sizing rules were narrowed so they do not affect the icons.

Codex found that the configured database still returns text allergen statuses and updated the menu API to handle both text and Boolean values. All 52 integration tests passed, with coverage for both formats. Headless Chrome confirmed that the Eggs icon loads below the Orange Chicken photo using data read from the configured database.

Codex prepared a migration for the production branch using the text labels and defaults verified on dev. A disposable PostgreSQL test verified conversion of all ten columns, preservation of nutrition values and existing text labels, and safe reapplication.

At the user's subsequent request, Codex replaced the unapplied text migration with a Boolean migration, removed text normalization from the customer API, and applied the Boolean migration to Neon dev. Codex verified all ten column types and compared all 158 nutrition rows before committing. All 52 integration tests passed. Production was outside this change.

After dev was refreshed, Codex removed the menu query's dependency on the unused `allergen_data_source` column and tested the menu with that column absent. All 52 integration tests passed, and headless Chrome verified the Eggs icon beneath Orange Chicken using the refreshed dev data.

## Manager menu item editing (Codex)

At the user's request, OpenAI Codex added a manager-only editor for active menu items. The editor loads the current classification and recipe, lets managers add, remove, or adjust ingredient quantities, and lets them set the included entrée count for meals. Codex reused the existing menu and inventory tables and saved classification and recipe changes in one transaction. Codex consulted the Neon and Neon Postgres skills for database workflow guidance.

Codex added an integration test covering manager access, recipe loading, rollback when a discontinued ingredient quantity is changed, and cashier meal selection after reclassification. All 53 integration tests passed against disposable local PostgreSQL.

## Kitchen restock report (Codex)

At the user's request, OpenAI Codex added a Restock report page to the kitchen staff area and linked it from the active and completed order views. The page uses the existing kitchen PIN session and manager restock query to show active inventory at or below its minimum, with quantities and units.

Codex added integration coverage for kitchen sign-in, navigation, and report filtering, including items exactly at the minimum. All 54 integration tests passed against disposable local PostgreSQL. Verification used Flask responses.

At the user's follow-up request, Codex updated the kitchen navigation to show Active, Completed, and Low inventory tabs and a Refresh control. The Low inventory tab opens the restock report, and Refresh reloads the current view. Codex verified the selected tabs and refresh destinations in integration tests. All 54 tests passed against local PostgreSQL.

## Cashier mode selection (Codex)

At the user's request, OpenAI Codex updated the cashier's Switch Mode button to open the shared mode menu for Cashier, Manager, Kitchen, and Customer ordering. Codex moved the active-order confirmation to the Manager option, so cashiers can open the menu and return to their order. Codex verified the rendered links, confirmation, and cart retention with Flask's test client using mocked database calls.

## Cashier rewards redemption by email (Codex)

At the user's request, OpenAI Codex added email lookup and points redemption to the cashier ticket. Codex reused the existing customer account emails, meal reward costs, and guarded point deduction. The cashier can apply points to one eligible meal per ticket and preview the discounted total before checkout. Extra portions are charged separately. Points are deducted in the same transaction that records the order and updates inventory.

Codex consulted the Neon and Neon Postgres skills and verified the flow against disposable local PostgreSQL. All 56 integration tests passed, including case-insensitive email lookup, removal of an applied reward, a balance change before checkout, and rollback after an order write fails.

After the cashier reported a missing email column, Codex verified the schema on the configured Neon database and applied the existing customer email migration. All 11 customer rows were present afterward, with no emails populated yet. Existing Google-linked customers populate their email through the existing sign-in flow.

At the user's follow-up request, Codex added optional rewards account lookup on any cashier purchase. Checkout now awards points at the account's existing tier on the paid pre-tax subtotal, including on orders without a redemption. The point award, order, and inventory changes commit together. All 57 integration tests passed against disposable local PostgreSQL, including a drink-only purchase for an account with zero points and a subsequent checkout without an attached account.

At the user's request, Codex connected cashier purchases with an attached rewards account to the customer's Previous orders tab. Cashier checkout saves the receipt in the existing account order history in the same transaction as the sale. All 57 integration tests passed against disposable local PostgreSQL, with coverage for receipt totals, rewards, duplicate checkout retries, reorder, and account isolation.
