-- Migration 011: record when a single-use promocode was used.
-- is_active alone cannot tell "used" from "expired": the bot's daily job also
-- switches off expired codes.
-- Idempotent: safe to re-run on every startup. One DO block for asyncpg.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'promocode' AND column_name = 'used_at'
    ) THEN
        ALTER TABLE promocode ADD COLUMN used_at TIMESTAMPTZ NULL;

        UPDATE promocode p
        SET used_at = now()
        WHERE p.is_single_use
          AND NOT p.is_active
          AND EXISTS (SELECT 1 FROM booking b WHERE b.promocode_id = p.id);
    END IF;
END
$$;
