-- Kitchen order status tracking. Apply to dev first. Safe to re-run.
-- Only orders inserted after this migration get a status; historical orders are not
-- backfilled, so they never appear in the kitchen queue.

BEGIN;

-- Allowed statuses. Add a row here to introduce a new status.
CREATE TABLE IF NOT EXISTS order_status (
    status_code VARCHAR(20) PRIMARY KEY,
    display_name VARCHAR(40) NOT NULL,
    sort_order INTEGER NOT NULL UNIQUE
);

INSERT INTO order_status (status_code, display_name, sort_order)
VALUES
    ('pending', 'Pending', 1),
    ('working', 'Working', 2),
    ('finished', 'Finished', 3)
ON CONFLICT (status_code) DO NOTHING;

-- Current status of each tracked order.
CREATE TABLE IF NOT EXISTS kitchen_order (
    order_id INTEGER PRIMARY KEY REFERENCES Orders(OrderID) ON DELETE CASCADE,
    status_code VARCHAR(20) NOT NULL REFERENCES order_status(status_code),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS kitchen_order_status_idx
    ON kitchen_order (status_code, updated_at);

-- Every status change, for undo context and kitchen timing reports.
CREATE TABLE IF NOT EXISTS kitchen_order_history (
    history_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES Orders(OrderID) ON DELETE CASCADE,
    status_code VARCHAR(20) NOT NULL REFERENCES order_status(status_code),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS kitchen_order_history_order_idx
    ON kitchen_order_history (order_id, changed_at);

-- Every new order starts as pending, whichever app created it (kiosk, web cashier,
-- or Java cashier).
CREATE OR REPLACE FUNCTION kitchen_track_new_order() RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO kitchen_order (order_id, status_code)
    VALUES (NEW.OrderID, 'pending')
    ON CONFLICT (order_id) DO NOTHING;

    INSERT INTO kitchen_order_history (order_id, status_code)
    VALUES (NEW.OrderID, 'pending');

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS kitchen_track_new_order ON Orders;

CREATE TRIGGER kitchen_track_new_order
    AFTER INSERT ON Orders
    FOR EACH ROW EXECUTE FUNCTION kitchen_track_new_order();

COMMIT;
