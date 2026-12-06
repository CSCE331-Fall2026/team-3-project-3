# Sprint 3 — Meeting Minutes

> Project manager: update this file after every meeting. Keep entries brief — detailed progress lives on the GitHub Projects board.
**Goal:** Ship the final product: refine the customer rewards program and all interfaces based on User Study 2 feedback, round out the manager reporting tools, and harden accessibility, performance, and stability. Outcome: final deployed MVP with polished workflows for every user type (customer, cashier, manager, kitchen staff).
______________________________________________________________________

## Meeting 1 — Sprint Planning

- **Date/time:** 2026-11-30, ~30 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
people staying in same teams
ui looks good according to most people
shakir will handle story 4 for wcag 2.2 aa compliance
vishanth will handle story 5 (documentation)
jp will handle story 2 (cashiers have login option for customers)
madelyn will handle story 1 editable menu items
max will handle story 3
vishanth need to have a way to store email in db - story 6


**Blockers raised:**


## Meeting 2 — Sprint standup

- **Date/time:** 2026-12-01, ~20 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
backend working fervently on getting the db support for customer emails
backend will adjourne the story 4 until complete
frontend waiting patiently


**Blockers raised:**
jp waiting on db to get emails/acc setup
backend without blockers

## Meeting 3 — Sprint standup

- **Date/time:** 2026-12-02, ~20 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
kitchen staff need to see restock report (use the same from manager side)

business as usual


**Blockers raised:**

## Meeting 4 — Sprint standup

- **Date/time:** 2026-12-03, ~21 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
backend finished the db management for emails
frontend just needs to add sign in feature from cashier for entering in customer emails


**Blockers raised:**

## Meeting 5 — Sprint retrospective

- **Date/time:** 2026-12-04, ~14 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Burn-up chart:** snapshot uploaded to `/sprint-materials/sprint3-burn-up.jpg`

**Sprint velocity**

- Story points planned: 13
- Story points completed: 13 (all seven stories done and deployed; Story 2 landed on the final day)
- Reflection (were we over/under-committed? why?):
  We were fully committed and finished everything, but only just. Story 2
  (cashiers logging customers in) depended on the email storage backend, which
  only landed mid-sprint, so the front-end piece shipped on the last day.
  The risk was a dependency problem more than an estimation problem.

**What went well:**

- customer email storage dropped into the db without breaking existing ordering (vishanth)
- stories were split clearly from day one, everyone knew what they owned (shakir, jp)
- editable menu items came together cleanly on the manager side (madelyn)
- switch mode button ended up covering more pages than the story asked for (max)
- render deployment stayed reliable the whole sprint, pushes just worked (max)
- kitchen restock report was fast because we reused the manager view (vishanth)

**What didn't go well:**

- we duplicated effort, five copies of the same restock issue ended up on the board (jp)
- story scope stayed fuzzy until late, especially what story 2 actually required (shakir)
- menu item editing surfaced recipe edge cases we had not planned for (madelyn)
- finals week squeezed most of the work into the last couple of days
- deploying happened at the very end of the sprint, no buffer for user feedback (max)
- story 2 only landed on the last day because the backend email work it needed arrived late (max)

**Action items to adjust future sprints:**

- Write each story's acceptance criteria on the card at planning so scope is not negotiated mid-sprint
- Start stories with backend dependencies first so the front end is never blocked waiting on the db
- One issue per story on the board; close duplicates at creation instead of letting them pile up
- Keep some buffer before the sprint ends for deployment and a last round of user feedback


______________________________________________________________________




