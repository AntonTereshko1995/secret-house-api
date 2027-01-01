CREATE INDEX IF NOT EXISTS ix_promocode_assigned_contact
  ON promocode (assigned_contact)
  WHERE assigned_contact IS NOT NULL;
