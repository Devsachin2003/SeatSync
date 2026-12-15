# 90-second sandbox demo

Start the [local stack](../README.md#run-the-local-demo). Before recording, run these commands in a private terminal. The first resets the fixture flags using new revisions. The second prints the local reviewer token. Keep it off screen.

```sh
docker compose exec -T api python -m backend.seed --refresh
docker compose exec -T api cat /tmp/seatsync-reviewer
```

**0–20 seconds · Find the mismatch**

Open [SeatSync](http://127.0.0.1:8040), refresh and select Northstar Labs. Billing includes Advanced Reports. Provisioning has it disabled. Point out the independent revisions, event IDs and ages. Cedar Studio has missing evidence, so it has no repair button.

**20–45 seconds · Reject a stale approval**

Return to Northstar Labs. Click **Review repair** and note the two displayed revisions. With the review still open, simulate new observations in a separate terminal.

```sh
docker compose exec -T api python -m backend.seed --refresh
```

Paste the token into the password field, check the account-specific consent box and click **Approve & enable**. The old revisions receive HTTP 409. The server leaves provisioning disabled.

**45–70 seconds · Approve fresh evidence**

Click **Refresh case**. Read both new revisions and the rejection in **Repair history**. Reopen the form, enter the token, explicitly approve and submit. Show **Matched**, the unchanged billing observation, the provisioning revision increment and the new repair event in the timeline.

**70–90 seconds · Replay**

Replay the current events without advancing the revisions. Refresh the workbench.

```sh
docker compose exec -T api python -m backend.seed
docker compose exec -T db psql -U seatsync -c "SELECT case_id, outcome->>'result' AS result, count(*) FROM repair_audit GROUP BY 1, 2 ORDER BY 1, 2;"
```

The seed reports nine duplicates on the standard five fixtures. No additional repair appears. Counts include previous runs because the audit is append-only. To verify exact approval retries, run `docker compose run --build --rm tests python -m pytest -q backend/tests/test_repairs.py -k simultaneous`. That test sends eight simultaneous HTTP requests sharing one key and verifies one event, one successful audit record and identical outcomes.

## Recorded local run

| Step | Billing | Provisioning | Result |
| --- | --- | --- | --- |
| [Before](before.png) | r43 entitled | r18 disabled | Paid but missing |
| [Stale approval](stale.png) | r44 entitled | r19 disabled | 409 for the displayed r43/r18 pair |
| [Fresh approval](after.png) | r44 entitled | r20 enabled | 200, matched |
| Replay old disabled event and successful approval | r44 entitled | r20 enabled | Duplicate event, original 200 outcome, unchanged history |

The second row shows actual server revisions while the screenshot shows the frozen review. Revision numbers depend on how many times the fixtures have been refreshed.
