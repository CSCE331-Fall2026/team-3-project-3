# Team 3 — Panda Express POS Web App

A publicly hosted, WCAG 2.2 AA–compliant point-of-sale and inventory web app for Panda Express that serves cashiers, managers, kitchen staff, and customers, who can place their own orders and earn rewards.

## Live Links
- **Deployed app:** https://team-3-project-3-i30w.onrender.com/
- **Documentation:** https://maxleal5.github.io/team-3-project-3-docs/ — auto-generated API docs (Python via pdoc, JavaScript via JSDoc). Source lives in [`docs/api/`](docs/api/index.html); rebuild with `docs/regenerate-docs.sh` and push to the [docs repo](https://github.com/maxleal5/team-3-project-3-docs) to update the site.
- **Project board (backlog + burn-up):** https://github.com/orgs/CSCE331-Fall2026/projects/22

## Roles

| Name              | Role                         |
| ----------------- | ---------------------------- |
| Max Leal          | Project Manager & Full-stack |
| Madelyn Jaynes    | Front-end Lead               |
| JP Roque          | Front-end Lead               |
| Shakir Islam      | Back-end Lead                |
| Vishanth Yoganand | Back-end Lead                |

## Novel Feature

**What it is:**
A customer rewards program. Signed-in customers earn points on every order and can redeem them for free menu items at checkout. Cashiers can attach a customer's account by email at the register, redeem points on their behalf, and the order then appears in the customer's online order history. Points balances and redemption history are stored in our database and displayed on the customer's account page.

**Motivation:**
Adding customer logins gives us the opportunity to reward repeat business. Rewards give customers a reason to sign in and order directly. This also gives managers data on repeat visits and redemption trends they can use in reports. The feature mainly serves customers, with secondary value for managers and cashiers: cashiers can apply a customer's rewards to an order at the register.

## Tech Stack

- **Front-end:** Python, Flask
- **Back-end:** Java/JDBC
- **Database:** Neon
- **Hosting service:** render
- **Authentication:** Google OAuth2

## Web app (customer, cashier, manager, kitchen)

One Flask app serves all four interfaces.

| URL            | Interface                                                                | Code                                     |
| -------------- | ------------------------------------------------------------------------ | ---------------------------------------- |
| `/`            | Customer ordering: photo menu, meal builder, cart, guest or Google login | [`src/customer`](src/customer/README.md) |
| `/staff`       | Staff mode select                                                        | [`src/staff`](src/staff)                 |
| `/cashier`     | Cashier POS: meals, drink sizes, duplicate/edit ticket lines, checkout   | `src/staff`                              |
| `/manager/...` | Manager (PIN): inventory, menu prices, order history, reports            | `src/staff`                              |
| `/kitchen`     | Kitchen (PIN): today's ordered, in-progress, and completed tickets       | [`src/kitchen`](src/kitchen)             |

Run from the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # then fill in the Neon dev settings, CUSTOMER_SECRET_KEY, MANAGER_PIN and KITCHEN_PIN
.venv/bin/flask --app src.app run
```

Open http://127.0.0.1:5000 for customer ordering or http://127.0.0.1:5000/staff for staff mode selection. Apply the customer migrations in `src/customer/migrations/` to the target database. The manager profit columns need `Inventory.UnitCost`.

For the kitchen board, set `KITCHEN_PIN` and apply [the kitchen status migration](src/kitchen/migrations/001_order_status.sql) to the database. The migration tracks new orders from the cashier and customer checkout. Open **Staff → Kitchen** to start and complete tickets. **Completed orders** shows completed tickets placed on the current restaurant date, as determined by `POS_TIMEZONE`.

The cashier and manager pages are a Flask port of the Java Swing GUI in `src/team-3-project-1/gui`, using the same tables and the same checkout locking, so the Java app, the web cashier, and customer web orders can run against one database at the same time.

Tests (disposable database only): `CUSTOMER_TEST_DATABASE_URL=postgresql://... .venv/bin/python -m pytest src -q`

## Style guide and source review

Follow [STYLE-GUIDE.md](STYLE-GUIDE.md) for code, templates, configuration, and documentation. The root [Style Guide.pdf](Style%20Guide.pdf) contains the same current rules; the Project 1 PDF is retained as a historical reference. The [source-file index](docs/SOURCE-FILES.md) explains each maintained source file's purpose. Authors and reviewers apply the guide during review; `.editorconfig` supplies editor whitespace defaults.
