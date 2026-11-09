# Team 3 — Panda Express POS Web App

A publicly hosted, WCAG 2.2 AA–compliant point-of-sale and inventory web app for Panda Express that serves cashiers, managers, kitchen staff, and customers, who can place their own orders and earn rewards.

## Live Links
- **Deployed app:** https://team-3-project-3-i30w.onrender.com/
- **Documentation:** <Cloudflare URL or "TBD">
- **Project board (backlog + burn-up):** https://github.com/orgs/CSCE331-Fall2026/projects/22

## Roles
| Name | Role |
|------|------|
| Max Leal| Project Manager & Full-stack |
| Madelyn Jaynes | Front-end Lead |
| JP Roque | Front-end Lead |
| Shakir Islam | Back-end Lead |
| Vishanth Yoganand | Back-end Lead |

## Novel Feature
**What it is:**  
A customer rewards program. Signed-in customers earn points on every order and can redeem them for free menu items at checkout. Points balances and redemption history are stored in our database and displayed on the customer's account page.

**Motivation:**  
Adding customer logins gives us the opportunity to reward repeat business. Rewards give customers a reason to sign in and order directly. This also gives managers data on repeat visits and redemption trends they can use in reports. The feature mainly serves customers, with secondary value for managers and cashiers: cashiers can apply a customer's rewards to an order at the register.

## Tech Stack
- **Front-end:** Python, Flask
- **Back-end:** Java/JDBC
- **Database:** Neon
- **Hosting service:** render
- **Authentication:** Google OAuth2

## Customer interface

The separate customer ordering app is in [`src/customer`](src/customer/README.md). It includes a photo menu, customizable meals, a cart, guest ordering, and Google account login. See its README for database migration, configuration, and local startup instructions.

