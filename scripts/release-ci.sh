#!/bin/sh
set -eu
project="seatsync-check-$$"
export RELEASE_PORT=${RELEASE_PORT:-18041}
export RELEASE_IMAGE=${RELEASE_IMAGE:-seatsync-release:ci}
stack() {
  docker compose -p "$project" -f compose.release.yaml "$@"
}
cleanup() {
  stack down --volumes
}
trap cleanup EXIT
scripts/build-release.sh "$RELEASE_IMAGE"
scripts/build-release.sh seatsync-release:repeat --no-cache
first=$(docker image inspect --format '{{.Id}}' "$RELEASE_IMAGE")
second=$(docker image inspect --format '{{.Id}}' seatsync-release:repeat)
if [ "$first" != "$second" ]; then
  echo "Rebuild mismatch $first vs $second" >&2
  exit 1
fi
echo "Identical release image IDs $first"
stack up -d --wait || { stack logs; exit 1; }
stack run --rm --no-deps -T init
stack exec -T db psql -U seatsync -v ON_ERROR_STOP=1 <<'SQL'
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
    AND has_table_privilege('seatsync_reader', oid, 'INSERT,UPDATE,DELETE,TRUNCATE')
  ) THEN
    RAISE EXCEPTION 'Public reader has write privileges';
  END IF;
END $$;
SQL
python3 scripts/verify-public.py "http://127.0.0.1:$RELEASE_PORT"
