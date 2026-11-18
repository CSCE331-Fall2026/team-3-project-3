# Sprint 2 — Meeting Minutes

> Project manager: update this file after every meeting. Keep entries brief — detailed progress lives on the GitHub Projects board.
**Goal:** Expand to authenticated customer self-ordering during service hours and deliver a first working version of our novel feature, [NOVEL FEATURE NAME], so User Study 2 can gather real customer feedback. *(Teams of 5: kitchen staff can view live inventory.)*
- fix editable orders when selected from past orders on kiosk
- create a view to see more information about the food for nutritional information, allergy information, vegan, halal, kosher, spicy
- have a button to distinguish whether credit card / dining dollars

**Outcome:** Deployed URL where a customer can log in and place their own order while the novel feature works end-to-end for at least one user type, with User Study 1 improvements folded in.
______________________________________________________________________

## Meeting 1 — Sprint Planning

- **Date/time:** 2026-11-10, ~50 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
finished sprint 1

-edit prev orders kiosk

-see food information like nuts and nutrional value (for allegeries, vegan, halal, etc)

-distinguish between dining dollars/ credit card for payment method (do not implement actual payment processing)

**Blockers raised:**

- need to wait for user stories to proceed with planning

______________________________________________________________________
## Meeting 2 — Sprint Planning

- **Date/time:** 2026-11-11, ~52 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
backend needs to get data for nutrional information (nuts, vegan, spicy, gluten free, seed oils, allergies)
backend adding bool to menu items for allergies, each customer will have membership status for db - update erd
frontend kitchen staff can see current orders
backend orders need to have status like finished, working, pending for kitchen staff
frontend will make kiosk orders editable
frontend will deal with imagery for the nutrional information and the other labels
frontend will need to make a button for how they will pay (credit card or dining dollars)
rewards will be in a redeem section in kiosk, 10 pts per dollar (pretax), set tiers for rewards
(basic, black panda, red panda, po),  10 pts/$, 11 pts/$, 12 pts/$, 13 pts/$ respectively

**Blockers raised:**

## Meeting 3 — Sprint Planning

- **Date/time:** 2026-11-13, ~18 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
not alot done so far...
backend will finish the order status for kitchen staff (vishanth)
frontend working on kiosk editable orders (madelyn)
frontend will make a separate page for kitchen staff (madyln)
max will help in frontend for rewards
will add another option for payment - points
backend needs to store payment information
frontend will have a manager view to evaluate the payment information distribution

blockers:
backend without blockers
frontend (jp) no blockers
frontend needs food tags in db in order to use them, and they need the kitchen staff status


## Meeting 4 — Sprint Planning

- **Date/time:** 2026-11-16, ~30 minutes
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**

madelyn did editable bowls - similar to cashier interface one (works though)
jp fixed points 1 2.5 5.0 points per order
max will go work on rewards for frontend
vishanth finished the rewards on the db
vishanth working on kitchen staff
shakir working on nutrional info
all user studies completed


**Blockers raised:**
fontend on dev env until backend pushes to prod

## Meeting 5 — Sprint Planning

- **Date/time:** 2026-11-18,
- **Attendees:** Max, Vishanth, JP, Madelyn, Shakir
- **Absent:** Null

**Decisions made and progress:**
shakir created frontend nutrional information
vishanth created backend for kitchen staff
vishanth obliterated chatgpt in chess
jp created payment buttons for payment selection
madelyn finished editable bowls
backend side for rewards finished
sprint 3:
mad - rewards notification for how many points to be used pushed to sprint 3
add customer emails: have cashier have a way to save user info for points
add cashier button to switch to other menus easily



backend db contains text for some nutrional information - needs to be fixed to be boolean for allergies

**Blockers raised:**
no blockers but madelyn couldn't figure out how to get more storage in ipad


