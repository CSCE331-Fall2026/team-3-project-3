# Sprint 1 — Meeting Minutes

> Project manager: update this file after every meeting. Keep entries brief — detailed progress lives on the GitHub Projects board.

**Sprint goal:** Stand up a publicly hosted, WCAG 2.2 AA-compliant web application connected to our PostgreSQL database (migrated from AWS to Neon this sprint), with Google OAuth2 account creation/login and role-based access. Deliver the first workflows for all three user types so User Study 1 can test them: customer order history and menu photos, manager restock and profit-margin reports, and editable bowls/plates.

**Definition of Done (agreed by whole team, applies to every user story):**

- [x] Code tested
- [ ] Merged to main via reviewed pull request — NOT MET this sprint (we committed directly to main; fix for sprint 2)
- [x] Deployed to public host
- [x] All AI use cited in AI-USE.md
- [x] Any DB schema or data changes noted in CHANGELOG.md

______________________________________________________________________

## Meeting 1 — Sprint Planning

- **Date/time:** 2026-11-03, ~18 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**

- decided on using neon for db, backend working on migrating database to Neon, frontend working on aggregating menu item photos

**Blockers raised:**

- Lots of exams this week so most work to be done in class

______________________________________________________________________

## Meeting 2 — Daily Scrum (Stand-up)

- **Date/time:** 2026-11-04 ~30 mins
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** null

**Progress since last meeting:**

still working on db, oath almost working
porting code so as to maintain older functionality

______________________________________________________________________

## Meeting 3 — Daily Scrum (Stand-up)

- **Date/time:** 2026-11-05 ~24 mins

- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir

- **Absent:** null

- Neon dev database live and customer Flask app built (menu photos, cart, guest + Google login)

- Order history and reorder (Story 1) and menu photos (Story 2) were both done locally

- **Blockers to raise:** nothing deployed to public host yet and migration not applied to production

**Decisions made:**

backend/pm work on hosting

______________________________________________________________________

## Meeting 4 — Daily Scrum (Stand-up)

- **Date/time:** 2026-11-06 ~15 mins
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** null

**Talking points to cover (based on board state):**

- Customer app deployed to Render (https://team-3-project-3-i30w.onrender.com)
- **Blockers to raise:** DoD "reviewed pull requests" not met (direct commits to main); burn-up snapshot still needed

**Decisions made:**

- render was chosen to be the host as it was more seamless than others (vercel)

______________________________________________________________________

## Meeting 5 — Daily Scrum

- **Date/time:** 2026-11-09 ~24 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** null

**Progress since last meeting:**

- Manager restock report fixed to at-or-below threshold; daily profit margin report added (Stories 3–4)
- Cashier item duplication + editable bowls/plates done (Stories 5–6)
- oauth2 works as expected

**Blockers raised:**

- None

**Decisions made:**

- finish tying up loose ends
- gunicorn is now better than flask
- kitchen staff tab should be on cashier side that shows open orders shall be adjourned sprint 2
- madelyn working on re-activating feature for old menu items

______________________________________________________________________

## Meeting 6 — Sprint Retrospective

- **Date/time:** 2026-11-07 ~31 mins
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** null

**Burn-up chart:** snapshot uploaded to `/sprint-materials/sprint1-burn-up.jpg`

**Sprint velocity**

- Story points planned: 13
- Story points completed: 9 (Stories 1, 2, 3, 4, 5, 6 all done and deployed)
- Reflection (were we over/under-committed? why?):
  Mid-sprint we swapped the 5-point cashier schedule story for a 1-point item
  duplication story, so the revised plan was 9 points and we completed all 9.
  Against the original 13 we under-delivered on paper, but the gap is scope
  change, not unfinished work.

**What went well:**

- Neon migration was smooth (vishanth)
- Customer side set-up well (madylyn)
- all organized, well timed (shakir, jp)
- Customer app ended up more complete than planned (max)
- Deployment pipeline works end to end (max)

**What didn't go well:**

- Multiple people working in parallel when unnecessary (jp)
- Communication lacked full clarity (shakir)
- images collection incomplete (madeyln)
- Exams week compressed most work into the last two days
- Deploying happened at the very end of the sprint, no buffer for user feedback (max)
- Sprint goal/backlog drifted (schedule story) without updating the board right away (max)

**Action items to adjust future sprints**

- Use feature branches + reviewed PRs so the DoD is actually met
- Deploy on day 1 of the sprint, then iterate on the live URL
- Update the GitHub Projects board during each work session, not after
- Plan around exam weeks when estimating velocity

______________________________________________________________________

## Deployment & Board Status (end of sprint)

- **Publicly hosted MVP URL:** https://team-3-project-3-i30w.onrender.com
- **Complete end-to-end user workflow ready for feedback:** customer browses photo menu, builds a meal, and checks out as guest or Google-signed-in account (with order history + reorder)
