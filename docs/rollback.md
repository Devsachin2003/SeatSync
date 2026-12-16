# Rollback and recovery

Use this procedure if startup fails, readiness fails, the queue differs from the five expected cases, evidence links break, model inference becomes available or either write route returns anything except 403. If the release exposes writes or unexpected data, restrict public access under the authorized incident procedure first. Preserve request IDs and release metadata without capturing credentials.

## Before a change

Record the last verified Git revision, Render deployment ID, release configuration, database identity and schema revision. For a registry deployment, also record the digest and image pull permissions. Keep the previous image available. The M4 snapshot uses Alembic revision 0002. Record the previous release's required migration head before moving forward.

For a hosted database, use a verified managed recovery point or take a logical backup from an approved operator connection. The following commands assume PostgreSQL client tools compatible with the server and private libpq connection settings. Set `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, TLS options and a protected password file outside Git.

```sh
umask 077
psql -X -v ON_ERROR_STOP=1 -c 'SELECT version_num FROM alembic_version'
pg_dump --format=custom --file=seatsync-before.dump
pg_restore --list seatsync-before.dump
```

Keep the dump outside the project in protected storage. Verify restoration into a **different, empty database** before a risky migration. Provisioning that database or changing cloud access requires approval.

## Application or configuration failure

1. For the local release, preserve a known-good tag before trying a candidate. To recover, select that tag, restore the previous environment and recreate only the web container. The second command bypasses initialization.

   ```sh
   docker image tag seatsync-release:local seatsync-release:known-good
   RELEASE_IMAGE=seatsync-release:known-good docker compose -f compose.release.yaml up --no-deps -d --force-recreate --wait web
   python3 scripts/verify-public.py
   ```

   Run the tag command only while the local image is verified. Never overwrite a known-good tag with a failing candidate.

2. For an approved hosted rollback, select the last verified deployment in **Render → Events → Rollback**. Check its commit or registry digest. If it is unavailable, redeploy the known-good [Git commit](https://render.com/docs/deploys#deploying-a-specific-commit) or immutable image reference. Restore the previous internal reader URL, port, health check and public settings. [Render's rollback behavior](https://render.com/docs/rollbacks) can reuse old settings only for that rollback. Verify the persistent settings before the next deploy. A service rollback does not restore PostgreSQL.

3. Run `python3 scripts/verify-public.py "$DEMO_URL"` and repeat the browser checks from [deployment](deployment.md). Confirm the active commit or digest and correct database. Record outcomes and the recovery time.

## Database or migration failure

Keep the original database intact. Do not run an automatic Alembic downgrade or delete audit rows. Review migration compatibility and the current head. An application rollback alone is suitable only if the older release supports the current schema and snapshot.

For the isolated synthetic demo, the simplest recovery is an approved fresh database initialized with the previous known-good image's `init` command. Alternatively restore the backup with libpq settings pointing at the separate recovery database. Ensure reader roles exist first, or reapply approved grants after restoring.

```sh
pg_restore --exit-on-error --no-owner --no-privileges --dbname="$PGDATABASE" seatsync-before.dump
psql -X -v ON_ERROR_STOP=1 -c 'SELECT version_num FROM alembic_version'
psql -X -v ON_ERROR_STOP=1 -c 'SELECT (SELECT count(*) FROM cases) AS cases, (SELECT count(*) FROM source_events) AS events, (SELECT count(*) FROM repair_audit) AS repairs'
```

Expect five cases, nine events, zero repairs and the compatible revision. Restore reader grants, update the service's internal connection secret to the reader on the recovery database, redeploy the matching image and verify HTTP and browser behavior. Retain the original database and backup until recovery is accepted. Any resource deletion requires separate authorization.

## Local rehearsal

A deliberately incorrect connection to an uninitialized database caused the release web container to exit with status 1 before binding. Restoring the verified image and configuration succeeded, followed by the full HTTP checks. A separate local pg_dump/pg_restore drill recovered 5 cases, 9 events and 0 approvals. The initializer recognized the restored snapshot without adding rows. Hosted rollback and managed recovery have not been exercised.
