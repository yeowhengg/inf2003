-- Runs against both existing and fresh volumes; no initdb dependency.
\set ON_ERROR_STOP on
\getenv replication_password REPLICATION_PASSWORD
SELECT pg_advisory_lock(2003, 2);

SELECT 'CREATE ROLE replicator WITH LOGIN REPLICATION'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'replicator')
\gexec

SELECT format('ALTER ROLE replicator WITH LOGIN REPLICATION PASSWORD %L', :'replication_password')
\gexec

SELECT pg_create_physical_replication_slot('wiki_replica')
WHERE NOT EXISTS (SELECT FROM pg_replication_slots WHERE slot_name = 'wiki_replica');

DO $$
BEGIN
  IF EXISTS (
    SELECT FROM pg_replication_slots
    WHERE slot_name = 'wiki_replica'
      AND (slot_type <> 'physical' OR wal_status = 'lost')
  ) THEN
    RAISE EXCEPTION 'wiki_replica slot is incompatible or lost WAL; inspect and rebuild the standby explicitly';
  END IF;
END
$$;

SELECT pg_advisory_unlock(2003, 2);
\echo PostgreSQL replication account and slot ready.
