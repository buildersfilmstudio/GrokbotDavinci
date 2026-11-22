-- Worker presence is no longer time-limited. online is true while the
-- worker is polling with Resolve open, false after it reports that Resolve
-- quit, and NULL for rows that predate this column (unknown).
ALTER TABLE gbd_workers ADD COLUMN IF NOT EXISTS online boolean;
