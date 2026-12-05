-- Add the verified Google email to each customer profile.
-- Safe to apply if the column was added manually already.
BEGIN;

ALTER TABLE customer
    ADD COLUMN IF NOT EXISTS email TEXT;

COMMIT;
