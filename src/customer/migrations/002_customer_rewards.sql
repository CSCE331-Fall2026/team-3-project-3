-- Rewards tiers and point earning for signed-in customer orders. Apply to dev first.
-- Safe to re-run. Requires 001_customer_ordering.sql.

BEGIN;

-- One row per tier. A customer's tier is the highest tier whose threshold is at or
-- below their lifetime pre-tax spend, so thresholds can be changed here without a
-- code change.
CREATE TABLE IF NOT EXISTS reward_tier (
    tier_name VARCHAR(30) PRIMARY KEY,
    min_lifetime_spend NUMERIC(10, 2) NOT NULL UNIQUE CHECK (min_lifetime_spend >= 0),
    points_per_dollar INTEGER NOT NULL CHECK (points_per_dollar > 0)
);

-- A $0 tier must exist so every customer has a tier.
INSERT INTO reward_tier (tier_name, min_lifetime_spend, points_per_dollar)
VALUES
    ('Basic', 0, 10),
    ('Black Panda', 100, 11),
    ('Red Panda', 250, 12),
    ('Po', 500, 13)
ON CONFLICT (tier_name) DO NOTHING;

-- Total pre-tax dollars of signed-in orders. Existing customers start at $0 (Basic).
ALTER TABLE customer
    ADD COLUMN IF NOT EXISTS lifetime_spend NUMERIC(12, 2) NOT NULL DEFAULT 0
    CHECK (lifetime_spend >= 0);

-- Points awarded for each web order; guest orders keep 0.
ALTER TABLE customer_web_order
    ADD COLUMN IF NOT EXISTS points_earned INTEGER NOT NULL DEFAULT 0
    CHECK (points_earned >= 0);

COMMIT;
