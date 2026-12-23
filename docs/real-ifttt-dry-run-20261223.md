# Real IFTTT → Function Compute Dry Run — 2026-12-23

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

Status: **PASS for one owner-generated unknown-face event through the direct Frankfurt route, durable processing and Telegram reporting**. [Sanitized evidence](evidence/real-ifttt-dry-run-20261223.json).

## Scope and preflight

The owner enabled Aqara, generated one unknown-face event, then confirmed disabling that automation again and seeing a Telegram message. The specific sender of that observed message was not specified. The unknown-face interpretation uses the owner's previously confirmed Aqara automation mapping; IFTTT labels its trigger Camera detects motion.

Live preflight verified original function code/handlers, both `dry-run` aliases on version `1` without canary traffic, all three EDS/setup flags false, explicit RAM `Deny ecd:*`, dedicated Frankfurt worker dispatch and enabled one-minute recovery timer. IFTTT was Connected. The legacy Gogol n8n workflow had been unpublished in the preceding authorized stage.

Baseline SELECT-only inspection through Function Compute verified the dedicated `camsecevent` database and `camsec_worker` role with TLS/read-only transactions: four archived events, nine notifications/attempts and zero backlog. A bounded diagnostic was temporarily installed only on worker `LATEST`; published worker version `1` continued serving intake/timer wakes. No synthetic event or manual worker drain was sent.

## Correlated evidence

IFTTT activity increased from **43 to 44 runs**, with one new run at displayed time **December 23, 2026 at 11:53PM**. Aqara trigger, retained IFTTT Telegram action and Webhooks action all showed successful execution. Expanded webhook details showed POST directly to the Frankfurt intake with JSON v1 and a substituted Date value. The payload matched the archived event exactly. Numeric HTTP response status and request duration were not exposed in the inspected activity details.

Event: `06bab2d4-45ff-4d3a-a5a9-c4ddaa6c11ae`.

| Milestone | UTC |
|---|---|
| Durable intake receipt | 19:53:35.379987 |
| Worker started | 19:53:36.214522 |
| Dry Run finished | 19:53:36.221111 |
| Group report accepted | 19:53:36.450392 |
| Owner report accepted | 19:53:37.768109 |
| IT report accepted | 19:53:37.870907 |

The event completed as `dry_run` in **0.841124 seconds from durable receipt**, with exactly one processing attempt and one `processing_started` journal entry. All three Telegram reports were accepted within **2.490920 seconds from durable receipt**, one attempt each, message IDs 79, 80 and 81. These timings do not measure camera detection to cloud arrival; IFTTT's displayed Date has minute precision and no explicit offset.

Outcome had `actions=[]`, `verified=false`, `verification_recorded=false`. Each stored report explicitly said Dry Run and that live state was not verified. Telegram API acceptance is distinct from proof that all recipients read the messages. The separate IFTTT Telegram action remains a camera alert, not an EDS completion confirmation.

Final database sample contained five events (four Dry Runs, one historical duplicate), twelve notifications/attempts and zero event or notification backlog. IFTTT still showed 44 runs at the final activity check.

## Final state and limits

Original worker package and handler were restored and verified. Both functions' complete environment maps match their preflight backups, both code checksums are `11188110064335862089`, and both aliases remain version `1`. Temporary diagnostic removed; no new function version published. Applet remains Connected and recovery timer remains enabled. Aqara automation is off according to the owner's confirmation.

No EDS API call was made, including read calls. The previous application/database was not accessed or changed, and no command ran on its host. No application source code change was needed. Private configuration/result backups remain outside Git under `~/.local/share/CamSecEvent/deployments/real-event-20261223/`.

This establishes one real direct v1 delivery and Date substitution. It does not establish v1 retry deduplication, repeated/cold-start performance, live EDS behavior or automated video capture. Previous v1 identity and cold-start latency limitations remain open.
