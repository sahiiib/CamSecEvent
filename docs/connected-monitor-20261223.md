# Connected Dry Run observation — 2026-12-23

Status: **preflight passed; recovery timer and IFTTT applet enabled; five-minute quiet observation passed**. [Sanitized evidence](evidence/connected-monitor-20261223.json).

Subsequent validation: [one real unknown-face event passed through the direct route](real-ifttt-dry-run-20261223.md). Statements below about untested real delivery describe this earlier quiet observation only.

## Preflight and activation

- Rechecked the legacy `Gogol — Aqara IFTTT Webhook` workflow after its authorized unpublish: its Published badge remained absent after reload. The unrelated demo workflow was left unchanged.
- Read both Frankfurt functions, their published `dry-run` aliases, trigger configurations and dedicated role policy. Both aliases selected version `1`, without canary traffic; original handlers/code matched. EDS stop, unbind and Telegram setup flags were all false, with explicit RAM `Deny ecd:*`. Worker dispatch targeted the dedicated Frankfurt worker alias.
- Reopened saved IFTTT webhook settings: direct Frankfurt intake URL, POST, `application/json`, Bearer header and v1 body with the Date ingredient. AI assist was off; the separate Telegram action remained. No action settings were edited.
- The applet initially showed Connect. Its baseline activity was 43 runs, latest actual run December 16. Aqara remained disabled according to the owner's stated baseline; no Aqara setting was accessed or changed.
- Installed a temporary SELECT-only diagnostic on worker `LATEST` after privately backing up the original package/configuration. Published worker version `1` remained selected throughout. Database inspection verified `camsecevent`, `camsec_worker`, TLS and read-only transactions. Baseline: four archived events (three Dry Runs, one duplicate), nine notifications/attempts, no pending events or notifications.
- Enabled `queue-recovery-dry-run` at 19:35:45 UTC: `@every 1m`, worker qualifier `dry-run`, unchanged payload. Then connected applet `REDACTED_APPLET`; the page confirmed Connected and activity showed Listening for trigger notifications.

## Observation

Seven read-only database samples spanned **19:36:25.159227–19:41:29.695688 UTC**, **304.536461 seconds** after applet connection. Every sample retained the same four events, nine notifications and nine notification attempts. The latest event remained the prior synthetic recovery event at 19:18:11 UTC. Event and notification backlogs stayed zero.

Repeated IFTTT activity reads continued to show 43 total runs and no new actual execution; the new activity was Applet turned on. No synthetic event or manual worker drain was sent. This verifies quiet connected behavior with Aqara off; it does not prove real IFTTT delivery, Date substitution, timer invocation counts, or a comprehensive absence of platform log errors. Lost-wake execution was separately verified in the [recovery drill](recovery-timer-dry-run-20261223.md).

## Final state

- **Applet Connected; recovery timer enabled.** Both intentionally remain enabled for the next controlled stage.
- Aqara not activated. Legacy Gogol n8n workflow remains unpublished.
- Original worker package and handler restored. Both functions' handlers, complete environment maps and code checksum `11188110064335862089` verified against the preflight backup; both aliases still version `1`. Temporary diagnostic removed; no new function version published.
- No EDS call, including read APIs. No access to or change of the previous application/database; no command ran on the database host. No application source code changed.

Private evidence is stored outside Git under `~/.local/share/CamSecEvent/deployments/connected-monitor-20261223/`. The next step requires a separately authorized controlled Aqara event in Dry Run. Existing v1 retry-identity and cold-start latency limitations remain open.
