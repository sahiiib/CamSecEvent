# Direct IFTTT migration and cloud smoke test — 2026-12-23

Status: **synthetic backend Dry Run and v2 duplicate acceptance passed; real IFTTT delivery remains untested**.
See [sanitized evidence](evidence/direct-ifttt-dry-run-20261223.json).

## Completed

- Read both published Frankfurt `dry-run` aliases: version `1`, expected handlers and dedicated execution role; all three action/setup flags false. Read the dedicated RAM policy and confirmed explicit `Deny ecd:*`. Function code, versions and aliases were not changed.
- Created `ifttt-direct-dry-run` on intake alias `dry-run`, POST only, CORS disabled, opaque Bearer authentication with a distinct generated token. No worker public trigger or timer was added.
- Verified missing and wrong credentials return 403, GET returns 403, invalid JSON event schema returns 400, unresolved `{{Date}}` returns 400.
- Submitted exactly one synthetic v1 event to the HTTPS endpoint. HTTP 202 accepted in 0.807 seconds, receipt `31c18334-ff09-4f7a-a967-87ba5c40359d`, received `2026-12-23T18:30:17.588485Z`. The first cold handler execution (invalid body case) took 9.095 seconds, exceeding the provisional 5-second target. A 202 is a durable-intake acknowledgement, not proof of worker completion or Telegram delivery.
- Disconnected IFTTT applet `REDACTED_APPLET` for migration. Saved and reopened the editor to confirm the new FC URL, `Authorization: Bearer` header, JSON v1 body and Date ingredient. The old `X-Webhook-Key` header and n8n destination are no longer in the saved webhook action. AI Action assist remains off.
- Captured a redacted snapshot of previous IFTTT settings, and a private archive of cloud function/alias/policy configurations, new trigger credential and test evidence outside Git. The IFTTT snapshot excludes the old n8n header secret.
- Created a full-text index only on the dedicated CamSecEvent logstore after GetLogs failed with `IndexConfigNotExist`. The subsequent query succeeded but returned no indexed entries. This does not establish whether earlier unindexed logs exist or whether the worker ran.

## Read-only Function Compute acceptance follow-up

The owner explicitly retained the separate IFTTT Telegram action and kept the applet disconnected. No IFTTT action was edited in this follow-up.

A temporary diagnostic handler on worker `LATEST` used `default_transaction_read_only=on` and `SET TRANSACTION READ ONLY`, with bounded statement/lock timeouts and a UUID allowlist supplied per invocation. It verified database `camsecevent`, role `camsec_worker`, TLS enabled and transaction read-only `on`. Published alias `dry-run` remained on version `1`; synthetic intake work continued through that version.

- The existing v1 receipt completed as `dry_run`, one processing attempt, 4.542639 seconds from durable receipt to finish. Its outcome had zero EDS actions, no observations, `verified=false` and `verification_recorded=false`. Telegram API acknowledged Group, Owner and IT once each (message IDs 70, 71, 72).
- A synthetic v2 request returned HTTP 202 in 0.874 seconds and completed as `dry_run` in 3.954413 seconds with one attempt and three accepted Telegram reports (message IDs 73, 74, 75). This verified intake-to-worker execution using the deployed role without manual worker drains.
- Redelivery of the exact same v2 payload and source event ID returned HTTP 202 in 0.716 seconds, disposition `duplicate`, a separate archived receipt and the original canonical event ID. Database assertions confirmed zero processing attempts and zero notification rows for the duplicate; the original still had one attempt. Across the two canonical events there were exactly six accepted notification attempts and two `processing_started` journal entries.
- The first synthetic v2 fixture incorrectly included `+` in its ID and received HTTP 400. The fixture was corrected to the contract's allowed characters; application code and the event contract were not changed.

The temporary diagnostic was removed after verification. Worker `LATEST` was restored to `worker.handler`, original code checksum `11188110064335862089` and identical environment variables; the `dry-run` alias remained version `1`. No new version was published. Private configuration/result evidence is stored outside Git under `~/.local/share/CamSecEvent/deployments/database-acceptance-20261223/`; sanitized assertions and timings are in the linked evidence JSON.

## Remaining limits

1. The IFTTT applet remains disconnected, Aqara remains disabled, and no actual IFTTT delivery or live Date substitution was exercised. This is synthetic HTTPS → FC → PostgreSQL → worker → Telegram acceptance.
2. The saved IFTTT body uses v1 and has no stable source event ID. Identity-based duplicate suppression was verified with optional v2 only; do not treat Date as an event ID or claim v1 retries are exactly-once.
3. The earlier 9.095-second cold invalid-body request still exceeds the provisional five-second target. Warm successful requests are below one second; cold-start acceptance needs a separate performance decision/check.
4. No recovery timer was added by this initial test. The subsequent [recovery drill](recovery-timer-dry-run-20261223.md) verified synthetic lost-wake recovery; its timer is now disabled.
5. The retained IFTTT Telegram action is an independent camera notification, not a verified EDS completion report. Telegram API acceptance does not establish that a recipient read the message.

The prior Telegram action configuration for restoration is: account `Saheb IT-dept`, target `Private chat with @IFTTT`, message `{{Date}} {{DeviceName}} {{DeviceAction}} Stranger Face Detected`, preview enabled. No Telegram messages were removed.

No EDS invocation was made. Aqara was not changed. The prior application/database, n8n workflow and Singapore pilot were not modified. No command ran on the Frankfurt database host; inspection used the dedicated Function Compute database role. The synthetic event and any resulting records must be preserved and inspected, not replayed or deleted blindly.
