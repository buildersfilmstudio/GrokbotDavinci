-- Worker presence / poll admission without a time-limited session.
-- Existing gbd_sessions rows are unused by the worker after this change.
CREATE TABLE IF NOT EXISTS gbd_workers(
  id text PRIMARY KEY,
  last_claim double precision NOT NULL DEFAULT 0
);
