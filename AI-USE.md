# AI Use Disclosure

## Tool

OpenAI Codex was used as a coding assistant during this work.

## Image filenames

- Inspected the images in `pandaimages/` and renamed them using menu item names from `src/team-3-project-1/MenuItems.csv` where matches were available.
- Used descriptive filenames for additional products and shared base names for drink size variants.
- Incorporated user-provided drink identifications for Mango Guava Tea, Peach Lychee Refresher, Pomegranate Pineapple Lemonade, and Watermelon Mango Refresher.
- Changed filenames only; the image contents were not generated or altered by AI. Names were checked against the repository's menu data, not a live database connection.

## Customer ordering interface

At the user's request, Codex generated the separate `src/customer/` Flask application, including:

- HTML, CSS, and JavaScript for the photo menu, meal builder, drink sizes, cart, order review, and confirmation.
- PostgreSQL access for menu data, prices, availability, order storage, and inventory deductions.
- Google OpenID Connect login, guest sessions, account association, and checkout retry protection.
- A database migration for Google identity mappings and customer/guest order associations.
- Setup documentation, dependency declarations, environment configuration examples, and related README, changelog, and ignore-file updates.
- Automated integration tests covering ordering, inventory, concurrent checkout, retries, account association, and mocked authentication callbacks.

Codex consulted the existing Java cashier implementation and repository database documentation to align the new interface with the existing POS schema. It also consulted [Authlib's Flask documentation](https://docs.authlib.org/en/latest/oauth2/client/web/flask.html) and [Psycopg's transaction documentation](https://www.psycopg.org/psycopg3/docs/basic/transactions.html), and used the Sites and Neon skills as workflow guidance.

## Verification and limitations

Codex ran 21 integration tests successfully against an isolated temporary PostgreSQL database, checked JavaScript syntax, compiled the Python files, and checked for whitespace errors. The tests included simulated write failures, concurrent orders, and duplicate checkout requests.

No hosted Neon database migration or deployment was performed. Real Google authorization and visual browser testing were not completed. The application requires database configuration, the included migration, a session secret, and Google OAuth credentials for account login. Human review and testing against the configured development environment remain necessary; the automated checks do not establish production readiness.
