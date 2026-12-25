# Controlled live EDS test plan

Status: the authorized manual Stop-only trials passed; Dry Run and permissions were restored. See the linked results for current state. The plan below records the approved gates for testing of both privately identified test desktops. They are unused test resources; power cycling is authorized. Aqara must remain off and neither Bind nor Unbind may run in this trial. Test them sequentially with one primary target per event under the current implementation. The owner requested repository sanitization/publication after this stage. Exact IDs remain outside Git. See [current preflight evidence](stop-only-preflight-20261223.md).

Future test assignment changes are authorized only for `ali` and `saheb`, but the current trial explicitly excludes them. Production must never bind users: its assignment action is removal of all assigned users. Production recovery must not automatically rebind users; any future restoration of production access requires a separately authorized human-controlled process. Generic assignment-restoration guidance below applies only to the permitted isolated test scope.

## Production target configuration requirement

Update: [versioned target policies](versioned-target-policy.md) are implemented locally but not deployed. The primary/secondary limitation below describes the deployed historical release. New source blocks Unbind until its separate ordering gate is resolved.

The owner requires updating the production target list without editing Function code. Current environment configuration avoids hardcoded IDs but supports only primary/secondary slots, and selection of the secondary is coupled to Unbind. This does not yet satisfy a general configurable list.

Proposed design for later implementation: store a validated, versioned target policy in CamSecEvent's dedicated configuration storage, with an authorized administrative update path separate from the public webhook. Each policy has an explicit target list, EDS region, action flags and revision. Intake saves the resolved policy snapshot/revision with the event; worker checks the active revision before mutations and sends mismatches to review. Never silently retarget already queued work. Stop and Unbind apply to the explicitly selected list independently; adding a second Stop target must not require enabling Unbind.

Reject empty, malformed, duplicate or excessive target lists; disallow targets supplied by webhook callers; audit every configuration change and retain prior revisions for rollback. Missing/invalid configuration fails closed. Test revision changes while events are queued and during processing, unauthorized updates, rollback, and one/multiple targets with mocked EDS. A configuration rollback must not revive obsolete queued actions. This design is a requirement/proposal, not an implemented feature or authorization to expand this trial.

## Baseline and gates

The recorded real-source Dry Run passed intake, durable storage, worker processing and Telegram delivery. See [the evidence](real-ifttt-dry-run-20261223.md). This does not verify live EDS permissions, state transitions or recovery. Aqara was turned off by the owner afterward. The last recorded aliases are `dry-run` version 1 on both Frankfurt functions; the recovery timer was enabled. These are historical observations, not a fresh cloud audit.

The live trial is **Stop only, both approved test desktops sequentially, manually submitted events, Aqara off**. Keep the existing IFTTT Telegram action. Never touch the previous application/database. Do not enable Unbind. For each target, finish its event and all reports, verify results and quiescence before changing the primary target for the next immutable trial. Keep ingress and timer disabled, and restore Dry Run after the trials.

Blocking findings:

1. Code selects only the primary desktop for Stop-only, but includes the secondary when Unbind is enabled. Both functions must capture the same action policy; mismatch yields `needs_review`.
2. The [StopDesktops permission table](https://www.alibabacloud.com/help/en/wuying-workspace/developer-reference/api-ecd-2020-09-30-stopdesktops) specifies All Resources. An application target allowlist is not a RAM resource boundary. Before granting live permissions, either use an isolated test account/environment or obtain explicit acceptance of the broader action permission and verify the effective policy. Do not promise desktop-specific IAM confinement.
3. [ModifyEntitlement documentation](https://www.alibabacloud.com/help/en/wuying-workspace/developer-reference/api-ecd-2020-09-30-modifyentitlement) requires Running. The current reconciliation code removes users after Stopped. Unbind remains blocked until this discrepancy and effective authorization are resolved; any implementation adjustment needs separate approval and local tests.
4. There is no read-only EDS mode in the event worker. Enabling Stop is not a way to perform a harmless preflight. Future read-only EDS inspection must be a separately authorized operation.
5. EDS remains in `ap-southeast-1`; Function Compute is in `eu-central-1`. Do not change the EDS region to match FC.

## Stages and acceptance tests

| Priority / stage | Work after explicit execution approval | Pass criterion / abort condition |
|---|---|---|
| P0 — recovery baseline | Preserve a private source/configuration snapshot. Back up both functions' code, environment, aliases, triggers, roles and IFTTT configuration privately. Take a fresh backup of only CamSecEvent PostgreSQL and validate a restore in a disposable isolated container. | Identified release and rollback artifacts, checksum evidence, readable restore. No previous project DB access. Stop if any backup or scope is uncertain. |
| P0 — target and permission preflight | With Aqara off, disconnect IFTTT for the future maintenance window, disable recovery timer, verify no active workers or pending work. Separately inspect the exact approved test desktop's region, Running state, users, assignment flags and sessions. Save private before-state. Resolve RAM boundary above. Save all user work. | One approved disposable/test target; no sessions with unsaved work; no transitional state; queue empty and invocations quiescent. Existing deployments are not implicitly approved test targets. |
| P0 — prepare isolated live release | Keep the Dry Run role's explicit EDS deny unchanged. Prepare a separate worker execution role limited to the required Describe/Stop actions; no Start, Delete or ModifyEntitlement permission. Intake retains no EDS permission. Publish matching immutable intake/worker policies, pin dispatch and triggers to intended versions without weighted routing. | Offline tests pass; exact target and both policies match; rollback versions available. Keep sources disabled throughout the transition. |
| P1 — one manual Stop event | Submit one authenticated v2 request with a unique stable `source_event_id` through the normal HTTPS intake. Observe receipt, queue, journal, EDS observations and Telegram. Do not run an additional test via console or retry a timed-out request blindly. | Durable 202 receipt; one canonical event; recorded Stop intent/result for only the approved target; final Describe confirms Stopped; user assignments unchanged; Telegram reports verified Stop, not Unbind or Dry Run. |
| P1 — recovery exercise | Close ingress and timer, ensure work is quiescent, restore Dry Run release/roles. A separately authorized operator restores the original desktop power state and verifies it. | Original users unchanged; desktop Running again if originally Running; owner confirms login; no pending live work or further actions during at least five minutes of observation. |
| P2 — one real camera event | Only after the manual trial and recovery pass, approve a new window. Repeat preflight, configure the same one-target Stop-only release, connect IFTTT and enable the correctly pinned recovery timer. Owner briefly enables Aqara, creates one unknown-face event, then disables it. | Correlated IFTTT activity, durable event, verified Stopped state and Function Telegram report. The IFTTT Telegram action is only a trigger notification, not proof of EDS success. Return to Dry Run after the trial. |
| P3 — Unbind / two-target operation | Resolve the API state discrepancy, define recovery ordering, implement and locally test the agreed flow, then separately approve a one-target isolated trial before two-target rollout. | Observed power state and exact assignment state match policy for every target; no ASSIGNING flag; restoration of the original user list and power state verified. No rollout based solely on mutation ACKs. |

At the end of the currently agreed stage, sanitize source and evidence, check for secrets/internal identifiers, run local validation, and publish reviewed changes to `main` as the owner requested. This publication does not depend on completing the later P2/P3 production milestones. Keep private originals outside Git; do not publish the selected desktop IDs.

## Configuration for the first live trial

| Setting | Recorded Dry Run | Proposed Stop-only trial |
|---|---|---|
| `EDS_STOP_ENABLED` | `false` | `true` in matching intake/worker policy |
| `EDS_UNBIND_ENABLED` | `false` | `false` |
| `GOGOL_TELEGRAM_SETUP_ENABLED` | `false` | `false` |
| Primary target | Existing private configuration | Explicitly approved test desktop |
| Secondary target | Existing private configuration | Not selected by Stop-only; verify policy and audit scope |
| Aqara | Owner confirmed off | Off throughout manual trial |
| IFTTT / recovery timer | Last recorded enabled | Disabled during transition; manual trial dispatched by intake; timer enabled only after policy/queue checks if needed |

The intake policy flags describe intended worker actions; they do not justify giving the intake EDS permission. Change both functions only while ingress and recovery are stopped and outstanding invocations are accounted for. Do not reuse old queued events to test a new policy. Preserve every event and its history.

## Test measurements and stop conditions

- Record receipt ID, stable source ID, versions, policy, EDS request IDs, action intents/results, final observed states, worker outcome and Telegram acceptance IDs. Keep identifiers and raw responses private; publish redacted evidence.
- Current reconciliation polls for up to 90 seconds, worker timeout is 150 seconds, and the event deadline is 180 seconds from server receipt. These are different budgets, not proof of camera-to-completion latency. Measure both camera/IFTTT delay and server processing; any result beyond the agreed 180-second end-to-end target fails that acceptance criterion.
- Abort on wrong target, user-list change, unexpected mutation, pending/live work from a prior release, permission ambiguity, uncertain timeout, missing final state evidence, or misleading Telegram success. Preserve uncertainty as `needs_review`; do not repeat mutations to find out whether the first succeeded.
- Duplicate, concurrent-event, failed dispatch, permission-denied, interrupted mutation and Telegram failure tests remain mocked/local initially. Do not deliberately inject live failures or concurrent camera events in the first trial.
- A v2 stable ID enables the existing identity protections for the controlled manual test. Current IFTTT v1 does not supply a reliable unique source ID; one passing camera trial does not establish exactly-once processing.

## Rollback runbook

1. Contain new work: owner disables Aqara; disconnect IFTTT; disable recovery timer and restrict/disable live intake access. Preserve all received records.
2. For an emergency, remove the dedicated live worker's mutation permission and stop further dispatch. Permission changes can propagate asynchronously, and already accepted EDS actions may finish. Observe actual invocations/actions; do not declare containment from a configuration save alone.
3. Account for running and queued async invocations, including invocations pinned to the live version. An alias change does not cancel them. Do not delete evidence or blindly requeue uncertain work. Keep the live role denied until no live invocation can mutate.
4. Restore both known-good Dry Run versions, matching policies and dispatch qualifier; all three flags false; Dry Run role still denies `ecd:*`. Verify trigger qualifiers and no weighted routing. Reconcile remaining events only under the reviewed safe policy; policy mismatches require review.
5. Restore EDS separately: if the approved desktop was Running before the trial, an authorized operator uses StartDesktops and verifies Running and user login. The worker should not receive Start permission. If any future Unbind trial changes assignments, restore the exact saved list using the supported API/state ordering and verify assignments have completed. Never infer or broaden the original user list.
6. Watch for at least five minutes after quiescence. Require no new EDS mutations, no unresolved live queue, and accurate final reporting. Leave Aqara off. Re-enabling any source requires the agreed next window.

Code rollback cannot undo a stopped session or recover unsaved memory. The current Stop call does not choose `StoppedMode`; Alibaba documents a default that releases compute capacity, so restart can fail if capacity is unavailable. Resolve the recovery requirement before the trial: accept this explicitly for the test target, or separately approve an implementation change to use the supported capacity-retaining mode after checking applicability and cost. Do not promise an instantaneous or guaranteed restart.

## Publication and local verification for this planning turn

All 94 unit/integration tests passed with mocked external clients and a disposable local PostgreSQL container using `--network none`; dependency consistency and `git diff --check` passed. No EDS call or cloud change was made.

Publication preparation replaces account-specific deployment identifiers with private inputs and redacts infrastructure evidence. Private originals and raw trial evidence remain outside Git. Run local checks and review the staged files before publishing. A Git push is not a deployment or approval to enable live EDS.
