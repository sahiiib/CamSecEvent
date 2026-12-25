# Real Aqara Stop-only trial — 2026-12-24

Status: second real camera round and the later timed Stop-only round passed verified Stop and Telegram API reporting. The timed round estimates approximately 25 seconds from camera event to confirmed result, conditional on the owner-reported clock offset. First round remains needs-review because its timed verification expired during an EDS lifecycle/update transition. Both desktops were subsequently confirmed Stopped. Runtime code is unchanged.

## Scope and baseline

The owner authorized two sequential, isolated test desktops, Stop only, no Bind/Unbind. Fresh code/configuration snapshots and a CamSecEvent-only database backup were saved privately; restoring that backup in a disposable local container succeeded. The previous application and database were not accessed. A temporary worker role allowed Describe/Stop with the explicitly accepted Resource `*` scope, denied Start/Delete/entitlement changes, and was separate from the unchanged Dry Run role.

Both source code archives matched the repository Function files. The first round used immutable intake version 5 and worker version 4, with matching one-target policy, pinned dispatch and timer. Before the camera event, the primary was Running, the secondary Stopped, user assignments unchanged, and the connected source remained quiet for more than five minutes. The legacy n8n workflow was unpublished.

## Observed result

- IFTTT recorded one additional real applet run and accepted both its existing Telegram action and direct webhook action. No synthetic webhook was submitted.
- Intake received the event at 08:40:53.703295 UTC. The worker started at 08:40:54.673800 UTC and recorded one accepted Stop request at 08:40:55.514240 UTC, for the approved primary only.
- After 21 polls, the final worker observation was still `Stopping`. Processing ended at 08:42:25.030619 UTC: 90.356819 seconds of processing, 91.327324 seconds after receipt.
- The durable outcome is `incomplete`, event status `needs_review`, one attempt, with no verified success. All three Function Telegram reports were accepted. The owner supplied the matching warning message; the two supplied success messages belong to the preceding manual tests.
- Current code uses a 90-second reconciliation budget, distinct from the 180-second receipt deadline. Exact camera creation time was not supplied, so precise camera-to-receipt latency is unknown.
- Independent observation after rollback saw the primary transition to `FotaUpdating`; the secondary remained Stopped and both user lists were unchanged. This is not evidence that the primary reached Stopped within the acceptance window.

Alibaba describes `FotaUpdating` as an image update in progress ([DescribeDesktops](https://www.alibabacloud.com/help/en/wuying-workspace/describedesktops)). The underlying reason and update initiator were not established by this trial. Do not infer that simply increasing the polling timeout will meet the 180-second requirement.

## First-round containment and next gate (historical)

IFTTT was disconnected immediately after the event was observed. The owner confirmed Aqara off. After event/report completion, the live timer was disabled, the temporary role's policy detached and zero policies verified, both latest configurations restored, trial aliases redirected to version 1, and HTTP/timer restored to Dry Run. Recovery timer remains enabled on Dry Run. All three action/setup flags are false. No repeat Stop, Bind, Unbind, or second desktop trial was performed.

Raw event, notification, configuration, request and desktop identifiers remain in private local evidence outside Git. Preserve the original needs-review result; later observations must not retroactively convert it into an on-time success. Before another camera trial, investigate the primary's image-update state and establish a stable power state, then review bounded delayed verification and reporting behavior with local tests. Do not blindly repeat the mutation.

Post-rollback database observation ran from 08:44:23.898661 to 08:49:28.329504 UTC (304.431 seconds). Six samples showed no new events and zero event/report backlog. Final independent EDS read still showed primary `FotaUpdating`, secondary Stopped, and unchanged user assignments. The original primary Stopped baseline has therefore not yet been recovered. The owner reports having seen similar Alibaba pay-as-you-go lifecycle behavior previously; this is contextual evidence, not a confirmed root cause. Round two remains blocked pending stable infrastructure. No runtime code was changed; this sanitized report is local and has not been published.


## Second camera round

After the owner authorized continuing, a fresh independent read confirmed both desktops Stopped, Disconnected, with unchanged users. The first round result was preserved without requeueing. Preflight found no pending events/reports and verified original Dry Run configurations, no temporary role policies and first-round aliases on version 1.

The same explicitly approved temporary policy was attached for this round. Immutable intake version 6 and worker version 5 selected only the second desktop, with Stop true, Unbind/setup false and matching dispatch/trigger qualifiers. The operator started only that desktop and confirmed Running. The first stayed Stopped. IFTTT was connected, with a 317.452474-second quiet observation before inviting one camera event.

The owner created one unknown face, immediately disabled Aqara, and reported 13:14 Yerevan time (minute resolution). IFTTT recorded one new run, increasing the count from 45 to 46, with successful trigger, Telegram action and direct webhook action. IFTTT was disconnected immediately after receipt was observed.

| Measurement | Verified value |
|---|---|
| Receipt | 2026-12-24 09:14:14.751444 UTC |
| Worker start | 09:14:16.123237 UTC |
| One Stop request accepted | 09:14:16.962217 UTC |
| Final Stopped observation | 09:14:39.535739 UTC |
| Processing finished | 09:14:39.548089 UTC |
| Receipt to completion | 24.796645 seconds |
| Worker processing | 23.424852 seconds |
| Attempts / polls | 1 / 6 |
| Outcome | succeeded / stopped_confirmed / verified=true |
| Notification results | All three Function Telegram destinations accepted; owner confirmed seeing this round's success message |

Only one Stop action for the second desktop is recorded. Both original user assignments are unchanged; no Bind/Unbind ran. Exact camera-to-result latency is unavailable because the owner timestamp has minute resolution; receipt and completion fall within the owner-reported minute. This passing v1 camera event does not establish a general exactly-once guarantee.

Rollback disabled the live timer, restored the HTTP Dry Run qualifier and detached the temporary policy before restoring both functions. Alibaba rejected a redundant first-round alias update with `InvalidArgument: Can not update alias without any change`; the operator read the existing alias and skipped the already-safe update, then completed restoration. Both trial aliases now point to version 1, both latest configurations use their original Dry Run role and false flags, the temporary role has zero attached policies, and the recovery timer is enabled on Dry Run. Independent Describe confirmed both desktops Stopped and original users unchanged.

The private results archive was downloaded and checksum-verified locally. No runtime source changes or repository publication occurred during this test. Final post-rollback observation ran from 2026-12-24T09:16:16.276534+00:00 to 2026-12-24T09:21:31.283614+00:00 (315.007 seconds), with six database samples showing no new event and zero event/report backlog. The final independent EDS read again confirmed both Stopped with unchanged users.


The owner subsequently supplied an Aqara timestamp of 10:11:52 with a stated three-hour offset to Yerevan, but could not confirm it belonged to this second event. It is not used as correlated timing evidence. The conditional 167.5-second calculation is not an accepted camera-to-result measurement; that second round does not establish the 180-second end-to-end criterion. The separate timed round below supplies a conditional single-event measurement.


## Timed camera round — second test desktop

This is a separate real event from the two rounds above. Fresh private code/configuration backups and a CamSecEvent-only database backup were retained; a disposable local restore passed. A new, explicitly approved temporary role avoided re-enabling old immutable live versions. The owner accepted Describe/Stop with Resource `*`; the role denied Start/Delete/entitlement changes. Only the second test desktop was prepared for Stop, while the first stayed Stopped. The connected source passed a 329.591-second quiet baseline with empty queues before the owner created one unknown face and immediately disabled Aqara.

IFTTT increased from 47 to 48 runs; the trigger and both actions ran. The worker recorded one attempt, one accepted Stop for the second desktop, six polls, and `stopped_confirmed`. There were no Bind/Unbind actions. Independent post-event reads confirmed both desktops Stopped and users unchanged. All three Function Telegram destinations returned API acceptance; the owner has not separately confirmed seeing this round's success message.

| Measurement | UTC, 2026-12-24 | Yerevan (UTC+04:00) |
|---|---|---|
| Camera event, inferred from owner video review | approximately 10:59:56 | approximately 14:59:56 |
| Webhook received | 10:59:57.588221 | 14:59:57.588221 |
| Worker started | 10:59:57.799201 | 14:59:57.799201 |
| Stop request accepted | 10:59:58.621016 | 14:59:58.621016 |
| Stopped observed | 11:00:21.240439 | 15:00:21.240439 |
| Result finished | 11:00:21.245656 | 15:00:21.245656 |

The owner reported clip start **11:59:52 camera time**, with the event at **+4 seconds**, giving **11:59:56**. Using the previously reported camera-to-Yerevan offset of +3 hours gives these estimates:

- Camera event to webhook: **1.588221 seconds**.
- Webhook to result: **23.657435 seconds**, from server timestamps.
- Camera event to Stopped observation: **25.240439 seconds**.
- Camera event to finished result: **25.245656 seconds**.

Report the camera-to-result measurement as **approximately 25 seconds**. The arithmetic retains server precision, but the video inputs have whole-second resolution and the camera clock offset was not independently verified. Push arrival time was not supplied for this round and is not used as trigger time. This single conditional measurement is within the 180-second objective; it does not establish a production latency guarantee, eliminate the first round's update-related failure, or prove exactly-once delivery.

Rollback was verified: IFTTT disconnected; HTTP and recovery timer restored to Dry Run; original latest configurations and roles restored; trial aliases redirected to version 1; all action/setup flags false; temporary role has zero attached policies. Aqara remains owner-confirmed off. No runtime code changed and the previous application/database was untouched. Private cloud evidence was downloaded and checksum-verified. Post-rollback database samples at 11:04:34.237221 and 11:06:16.534412 UTC showed no new events and empty queues. This interval is only 102.297191 seconds, so the five-minute post-rollback runbook gate is **not evidenced as complete** for this round; a fresh quiet-window check is required before another live window.

See [sanitized timing evidence](evidence/timed-aqara-stop-20261224.json) and [production readiness plan](production-readiness-plan.md). Exact desktop, event, request, account and notification identifiers remain outside Git.
