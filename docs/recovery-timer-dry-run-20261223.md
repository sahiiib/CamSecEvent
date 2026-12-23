# Recovery timer Dry Run — 2026-12-23

Status: **isolated cloud preflight and synthetic lost-wake recovery passed**. Real IFTTT/Aqara delivery remains untested. [Sanitized evidence](evidence/recovery-timer-dry-run-20261223.json).

Later state: the legacy Gogol n8n workflow was unpublished, and the separately authorized [connected observation](connected-monitor-20261223.md) enabled the timer and applet. The disabled/disconnected state below describes the end of this earlier recovery drill.

## Preflight

- Both Frankfurt functions and their `dry-run` aliases had the original code, expected handlers, dedicated role and all three EDS/setup flags false. Both aliases selected version `1`, without canary traffic. The role policy explicitly denied `ecd:*`; worker dispatch targeted the dedicated Frankfurt worker alias.
- The saved IFTTT webhook still used direct Frankfurt HTTPS, POST, JSON v1 with the Date ingredient, and Bearer authentication. AI assist was off and the separate Telegram action remained present.
- The live IFTTT page unexpectedly showed **Connected**, contrary to the previous recorded state. It was disconnected before the drill and the resulting Connect button verified. No connection was enabled by this test; no webhook or Telegram action was edited. The reason for the prior connected state is unknown.
- The old n8n workflow opened at a sign-in page. Its active state could not be verified. This remains a prerequisite before authorizing real source activation.
- Read-only database inspection through Function Compute verified the dedicated database/worker role, TLS and read-only transactions. Baseline contained two completed Dry Runs and one duplicate, with zero event or notification backlog. No command ran on the database host.

## Lost-wake test

1. Backed up function configurations and worker package privately. Installed a bounded SELECT-only diagnostic on worker `LATEST`; published worker alias remained on version `1`.
2. Created `queue-recovery-dry-run`, disabled initially, targeting worker alias `dry-run`, schedule `@every 1m`, payload `camsecevent-recovery-dry-run`.
3. Temporarily published intake version `2` with only `EVENT_WORKER_FUNCTION` empty, preventing the immediate wake. Sent exactly one synthetic v2 HTTPS event. HTTP 202 took **3.454 seconds**; receipt was `122cf511-2d10-4d42-a62a-e4bbfc70d645`.
4. Returned the intake alias to version `1`. Before enabling the timer, SELECTs proved the event was `pending`, with zero processing attempts, journal entries or notifications. No manual worker drain was invoked.
5. Enabled the timer. The event completed as `dry_run` with one processing attempt and one `processing_started` journal entry. Durable receipt to finish was **4.212144 seconds**, below 180 seconds. This single sample is not a worst-case timer latency guarantee.
6. Telegram accepted one report each for Group, Owner and IT (message IDs 76–78), with exactly three notification attempts. Reports explicitly said Dry Run and that live state was not verified. Outcome had no EDS actions, `verified=false`, `verification_recorded=false`. Event and notification backlogs returned to zero. API acceptance does not establish recipient reading.

## Restoration and final state

The timer was disabled after acceptance. Cleanup initially attempted to restore an alias that was already restored; Alibaba rejected the no-op with `InvalidArgument: Can not update alias without any change`. The temporary helper was corrected to inspect the alias before updating it, and restoration then completed successfully.

Both functions' original code checksum (`11188110064335862089`), handlers and complete environment maps were verified after restoration. Both aliases select version `1`. Worker `LATEST` no longer contains the diagnostic handler. Intake version `2` remains as an inactive test version, not selected by the alias. The new timer remains present but **disabled**.

Raw configuration and result backups are private under `~/.local/share/CamSecEvent/deployments/recovery-timer-20261223/`; credentials and raw messages are excluded from repository evidence. Synthetic event records were preserved. No application source change was needed.

Aqara was not activated or edited; its disabled state is based on the owner's stated baseline. No EDS call was made, including read APIs. The prior application/database and Singapore pilot were not accessed or changed. IFTTT remains disconnected, with its Telegram action retained.

## Before the next real IFTTT test

Verify the legacy n8n route is inactive, refresh the safety flags/aliases and empty queue, then enable this timer as part of the separately authorized controlled test. Connecting the applet and activating Aqara are not covered by this completed drill. The existing v1 retry-identity limitation and earlier cold-start latency finding remain open; this v2 synthetic recovery test does not resolve them.

Timer configuration reference: [Alibaba timer trigger configuration](https://www.alibabacloud.com/help/en/functioncompute/api-fc-2023-03-30-struct-timertriggerconfig).
