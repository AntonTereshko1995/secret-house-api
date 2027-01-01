-- Migration 010: deleting a booking also deletes its guest review.
-- Without this the admin hard delete of a reviewed booking fails on the foreign key.
-- Idempotent: safe to re-run on every startup. One DO block for asyncpg.
DO $$
DECLARE
    fk_name TEXT;
BEGIN
    SELECT conname INTO fk_name
    FROM pg_constraint
    WHERE conrelid = 'guest_review'::regclass
      AND confrelid = 'booking'::regclass
      AND contype = 'f'
      AND confdeltype <> 'c'
    LIMIT 1;

    IF fk_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE guest_review DROP CONSTRAINT %I', fk_name);
        ALTER TABLE guest_review
            ADD CONSTRAINT guest_review_booking_id_fkey
            FOREIGN KEY (booking_id) REFERENCES booking(id) ON DELETE CASCADE;
    END IF;
END
$$;
