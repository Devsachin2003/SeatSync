# Release and deployment

Ship one Linux AMD64 image containing the Vite bundle, FastAPI and an offline database initializer. Use one dedicated PostgreSQL database. The local reviewer sandbox uses a separate image target, clock and volume.

## Rehearse locally

Use a clean checkout, Docker Compose v2+, Buildx with BuildKit timestamp rewriting and Python 3.11+. Apple Silicon needs Docker Desktop's Linux AMD64 emulation. Run from the repository root.

If Buildx reports that the Docker exporter is unsupported, run `docker buildx create --driver docker-container --name seatsync-build --bootstrap` once and `export BUILDX_BUILDER=seatsync-build` in the current shell. GitHub Actions uses this driver on its disposable runner.

```sh
scripts/test-ci.sh
scripts/release-ci.sh
scripts/build-release.sh seatsync-release:local
docker compose -f compose.release.yaml up -d --wait
python3 scripts/verify-public.py http://127.0.0.1:18040
```

The first two scripts run the same jobs as [GitHub Actions](../.github/workflows/ci.yml). Each cleans up its own disposable database. The last three commands leave a separate [read-only demo](http://127.0.0.1:18040) running. Stop it with `docker compose -f compose.release.yaml down`. The snapshot volume persists.

The release check builds twice, including one uncached build, and compares Docker image IDs on the same builder. It tests the UI, reruns the initializer to check idempotence, verifies database grants and runs the HTTP checks. The workflow has read-only repository permissions. It has no deployment step, registry credentials or paid model calls.

[The build script](../scripts/build-release.sh) uses pinned base-image indexes, hash-checked Python wheels, npm ci, a fixed build epoch and normalized layer timestamps. It exports an archive, loads it into Docker and removes the temporary archive. Record the commit, platform, BuildKit version, image ID and **registry digest** separately. Docker storage backends and registries can represent the same image differently. For rollback always use the registry digest from the actual push.

The release defaults to `serve` and always uses the public rules path. `init` is a one-off operation with owner credentials. It runs Alembic to head and seeds nine events in a transaction. An identical rerun verifies the data. A partial or unrelated dataset fails verification. Use an empty database dedicated to this snapshot, because migrations run before seed verification. The serving process checks the snapshot on startup and uses read-only database transactions. Its credentials should have only read grants. No reviewer token or model host is required.

## Hosted target and authorization

Target **Render Web Service from an existing image plus Render Postgres** in the same region. These are instructions for a future, approved deployment. No hosted endpoint is recorded.

As checked on 2026-12-15, [Render pricing](https://render.com/pricing) lists entry paid compute at $7/month for the web service and $6/month for Postgres, plus database storage at $0.30/GB and any applicable workspace or usage charges. [Free instances](https://render.com/docs/free) have limits including web spin-down after 15 minutes of inactivity and Postgres expiration after 30 days. Verify the checkout total and account eligibility again immediately before provisioning.

**Approval gate** — Before pushing code or an image, changing permissions, provisioning resources or making a service public, obtain approval for the exact destination, visibility, region, resources, charges and permissions. Verify the operator can push to the chosen registry and create and manage both services in the chosen Render workspace. Confirm image pull access and the ability to create a restricted database login. Keep the release local if access or approval is absent.

## Approved release steps

1. Run the local checks above. Confirm the working tree is clean. Save the currently deployed digest, service settings and database recovery point. Follow [rollback preparation](rollback.md) before a migration.

2. With registry publication approved and Docker already signed in to the authorized namespace, set `REGISTRY_IMAGE` to its full lowercase repository path, for example `ghcr.io/approved-owner/seatsync`. Publish the **tested** image without rebuilding it.

   ```sh
   : "${REGISTRY_IMAGE:?Set the approved registry path}"
   REV=$(git rev-parse HEAD)
   docker tag seatsync-release:local "$REGISTRY_IMAGE:$REV"
   docker push "$REGISTRY_IMAGE:$REV"
   docker buildx imagetools inspect "$REGISTRY_IMAGE:$REV"
   ```

   Record the published SHA-256 digest. Confirm it resolves to Linux AMD64. Configure [Render's registry pull credential](https://render.com/docs/deploying-an-image) for private images with only the approved pull scope.

3. After approval, create a dedicated [Render Postgres](https://render.com/docs/postgresql-creating-connecting) database in the selected region, preferably PostgreSQL 16 to match CI. Allow the authorized operator to initialize it via an approved private route or a restricted external connection with TLS. Supply the database owner URL as the secret environment variable `DATABASE_URL` in a private terminal. Both standard PostgreSQL URLs and SQLAlchemy psycopg URLs work. Keep passwords out of command history, logs and Git.

   ```sh
   : "${DATABASE_URL:?Supply the dedicated migration URL}"
   docker run --rm --platform linux/amd64 -e DATABASE_URL seatsync-release:local init
   unset DATABASE_URL
   ```

   Expect five cases and nine observations. If initialization fails, inspect logs and migration state before retrying. Do not point the initializer at any sandbox database.

4. In an authorized owner psql session on that database, create a dedicated login once and grant reads. Use a generated password via the interactive prompt. Keep the owner credentials out of the web service. For later releases, grant reads only on any additional required tables.

   ```sql
   CREATE ROLE seatsync_reader LOGIN;
   \password seatsync_reader
   GRANT USAGE ON SCHEMA public TO seatsync_reader;
   GRANT SELECT ON public.cases, public.source_events, public.snapshots,
       public.repair_audit, public.alembic_version TO seatsync_reader;
   SELECT relname, has_table_privilege('seatsync_reader', oid, 'SELECT') AS can_read,
       has_table_privilege('seatsync_reader', oid, 'INSERT,UPDATE,DELETE,TRUNCATE') AS can_write
   FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r';
   ```

   Expect read true and write false on all five tables. Check login connectivity. If role creation is unavailable, resolve it with the database administrator before continuing. Remove any temporary operator network access as authorized.

5. With public hosting approved, use **New → Web Service → Existing Image**. Enter `REGISTRY_IMAGE@sha256:…` with the recorded digest, select the database region, and leave the image command unchanged. Set the service secret `DATABASE_URL` to the database **internal** URL with the reader login and URL-encoded password. Set `SEATSYNC_MODE=public` and `SEATSYNC_PROVIDER=baseline`. The image binds Uvicorn to `0.0.0.0:$PORT` and supports [Render's default port 10000](https://render.com/docs/web-services). Select `/readyz` for health checks. No persistent web disk, background worker, model service or external MCP endpoint is needed.

6. Verify the assigned HTTPS URL from outside the host. Use the exact final origin without redirects.

   ```sh
   : "${DEMO_URL:?Set the approved HTTPS origin}"
   python3 scripts/verify-public.py "$DEMO_URL"
   ```

   The checker requires both health endpoints, HTML and asset files, five expected cases, matching detail, a baseline response even for agent requests, two HTTP 403s and an unchanged queue. It only attempts writes after checking public mode and the expected synthetic snapshot. Open the same URL in a browser, verify **Public read-only demo**, the snapshot date, evidence links and absent approval/model controls. Save the URL, digest, time and results. If any check fails, use the [rollback runbook](rollback.md).
