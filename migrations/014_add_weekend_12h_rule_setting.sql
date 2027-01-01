-- Migration 014: switch for the "12 hours on Fri/Sat only on the day of arrival" rule.
-- Idempotent: keeps the admin's choice on every restart.
INSERT INTO pricing_settings (key, value)
    VALUES ('is_weekend_12h_rule_active', 'true')
    ON CONFLICT (key) DO NOTHING;
