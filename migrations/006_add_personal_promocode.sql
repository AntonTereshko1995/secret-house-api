ALTER TABLE promocode
  ADD COLUMN IF NOT EXISTS assigned_contact TEXT DEFAULT NULL;

CREATE INDEX IF NOT EXISTS ix_promocode_assigned_contact
  ON promocode (assigned_contact)
  WHERE assigned_contact IS NOT NULL;
