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

## Free Render and Neon demo

The [public workbench](https://seatsync-d8yr.onrender.com/) serves the five synthetic cases. Check [process health](https://seatsync-d8yr.onrender.com/healthz) and [database readiness](https://seatsync-d8yr.onrender.com/readyz) independently. To repeat the full check from the repository root, run `python3 scripts/verify-public.py https://seatsync-d8yr.onrender.com`.

If the local Python installation lacks a CA bundle, use `SSL_CERT_FILE="$(.venv/bin/python -m certifi)" python3 scripts/verify-public.py https://seatsync-d8yr.onrender.com` with a local environment containing certifi. Keep TLS verification enabled.

The [Render Blueprint](../render.yaml) specifies one Free Docker web service in Ohio, manual deploys and a secret prompt for `DATABASE_URL`. It creates no database. Use a dedicated [Neon Free](https://neon.com/pricing) project for PostgreSQL.

- **Before provisioning**, check both plans and the remaining quotas. Use a [Render workspace without a payment method](https://render.com/docs/free) so excess usage suspends services or builds. Stop if either provider requires a payment method, paid upgrade, additional permissions without authorization or a paid add-on.
- Render can spin down after 15 idle minutes. Neon can also pause idle compute. Give the first page load time to wake both services.
- Render [checks the service every few seconds](https://render.com/docs/health-checks). Use `/healthz` for those probes to let Neon sleep. Startup verifies the database before listening. Use `/readyz` and the full verification script after each deployment to check actual database access.

## Release steps

1. Run the local checks above. Confirm the working tree is clean. For an existing deployment, save the current commit or digest, service settings and database recovery point. Follow [rollback preparation](rollback.md) before a migration.

2. **Choose the source.** For a [Git-based Docker build](https://render.com/docs/docker), record the tested commit with `git rev-parse HEAD` and skip to step 3. Render rebuilds from source, so verify the deployed commit and rerun the HTTP checks.

   **Optional registry path.** With registry publication approved and Docker already signed in to the authorized namespace, set `REGISTRY_IMAGE` to its full lowercase repository path, for example `ghcr.io/approved-owner/seatsync`. Publish the **tested** image without rebuilding it.

   ```sh
   : "${REGISTRY_IMAGE:?Set the approved registry path}"
   REV=$(git rev-parse HEAD)
   docker tag seatsync-release:local "$REGISTRY_IMAGE:$REV"
   docker push "$REGISTRY_IMAGE:$REV"
   docker buildx imagetools inspect "$REGISTRY_IMAGE:$REV"
   ```

   Record the published SHA-256 digest. Confirm it resolves to Linux AMD64. Configure [Render's registry pull credential](https://render.com/docs/deploying-an-image) for private images with only the approved pull scope.

3. Create a dedicated **Free** Neon project in a nearby region, preferably with PostgreSQL 16 to match CI. Keep scale-to-zero enabled. Use the primary branch's **direct** connection with pooling off, preserving Neon's TLS parameters. Supply the database owner URL as the secret environment variable `DATABASE_URL` in a private terminal. Both standard PostgreSQL URLs and SQLAlchemy psycopg URLs work. Keep passwords out of command history, logs and Git.

   ```sh
   : "${DATABASE_URL:?Supply the dedicated migration URL}"
   docker run --rm --platform linux/amd64 -e DATABASE_URL seatsync-release:local init
   unset DATABASE_URL
   ```

   Expect five cases and nine observations. If initialization fails, inspect logs and migration state before retrying. Do not point the initializer at any sandbox database.

4. In an authorized owner psql session on that database, create the reader with SQL. [Neon Console roles](https://neon.com/docs/manage/roles) can inherit administrator privileges. The release refuses to serve if its role can write to SeatSync tables. Use a generated password via the interactive prompt. Keep the owner credentials out of the web service. For later releases, grant reads only on any additional required tables.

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

5. Deploy the [Blueprint](../render.yaml) or configure [New → Web Service](https://render.com/docs/web-services) manually with these settings. Confirm a single **Free** web service and zero charges before deploying.

   | Setting | Value |
   | --- | --- |
   | Git source | [Devsachin2003/SeatSync](https://github.com/Devsachin2003/SeatSync), branch `main`, repository root, Docker runtime, `./Dockerfile`, auto-deploy off |
   | Alternative image source | Existing Image, `REGISTRY_IMAGE@sha256:…` |
   | Docker command | Leave blank to run the image's default `serve` command |
   | Health check | `/healthz` |
   | Secret `DATABASE_URL` | Direct Neon URL with the **reader** login, URL-encoded password and TLS parameters |
   | Environment | `SEATSYNC_MODE=public` and `SEATSYNC_PROVIDER=baseline` |

   Keep the database owner URL, reviewer token and model configuration out of the service. The final Docker stage binds to `0.0.0.0:$PORT`. Check that the deploy matches the tested commit or digest. The [rollback guide](rollback.md) covers both paths.

6. Verify the assigned HTTPS URL from outside the host. Use the exact final origin without redirects.

   ```sh
   : "${DEMO_URL:?Set the approved HTTPS origin}"
   python3 scripts/verify-public.py "$DEMO_URL"
   ```

   The checker requires both health endpoints, HTML and asset files, five expected cases, matching detail, a baseline response even for agent requests, two HTTP 403s and an unchanged queue. It only attempts writes after checking public mode and the expected synthetic snapshot. Open the same URL in a browser, verify **Public read-only demo**, the snapshot date, evidence links and absent approval/model controls. Save the URL, release commit or digest, verification time and results. If any check fails, use the [rollback runbook](rollback.md).
