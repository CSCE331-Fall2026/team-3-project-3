# Customer ordering interface

- Added `src/customer`, a Flask customer ordering app with menu photos, meal choices, drink sizes, cart review, Google login, and guest ordering.
- Added transactional checkout against the existing POS tables, inventory validation/deduction, and duplicate request protection.
- Added `src/customer/migrations/001_customer_ordering.sql` for Google identity mappings and customer/guest order associations. Apply to dev before running; no hosted database changes were applied as part of this implementation.
- Added environment configuration, setup documentation, and PostgreSQL integration tests.
