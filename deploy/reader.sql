-- Only mounted by the isolated local rehearsal, on first database creation.
CREATE ROLE seatsync_reader LOGIN PASSWORD 'local-reader-only';
GRANT USAGE ON SCHEMA public TO seatsync_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO seatsync_reader;
