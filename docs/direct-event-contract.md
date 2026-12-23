# Direct IFTTT event contract — version 1

Historical stage record: deployment and execution statements below describe this stage at the time it was written. See [current Stop-only results and safe final state](stop-only-preflight-20261223.md). The owner retained IFTTT's separate Telegram trigger notification; only the Function report establishes EDS outcome.

Stages 2–5 are implemented locally only. Do not change the active IFTTT route or deploy
this candidate yet. Stage 3 separates durable intake from worker processing; see
[durable processing](durable-processing.md) for database, dispatch and recovery details.

## Request

Use HTTPS POST to the Function Compute HTTP trigger, `Content-Type: application/json`,
and `Authorization: Bearer <deployment-secret>`. Authentication is enforced by the
configured Alibaba HTTP trigger, not by this Python handler. Local handler tests do
not test trigger authentication. Never put credentials in the body or repository.

The future IFTTT Webhooks Body template is:

```json
{"schema_version":1,"source":"aqara_ifttt","camera":"Gogol","event_type":"unknown_face_detected","reported_at":"{{Date}}"}
```

Use the Date ingredient in IFTTT. The template itself is not a valid delivered event:
`{{Date}}` must be substituted before delivery. A synthetic local example is:

```json
{"schema_version":1,"source":"aqara_ifttt","camera":"Gogol","event_type":"unknown_face_detected","reported_at":"December 16, 2026 at 02:39PM"}
```

| Field | Validation |
|---|---|
| `schema_version` | Integer `1`; strings, floats and booleans are rejected |
| `source` | Exactly `aqara_ifttt` |
| `camera` | Exactly `Gogol` |
| `event_type` | Exactly `unknown_face_detected` |
| `reported_at` | 1–128 printable characters, not whitespace-only; unresolved `{{…}}` markers rejected |

All five fields are required. Extra fields and duplicate JSON keys are rejected.
The body must be a JSON object. Callers cannot supply target IDs, users, regions,
action flags, test flags or Telegram destinations. EDS scope and Dry Run remain
deployment configuration. Familiar-face and motion-only events are rejected by this
EDS endpoint; archiving all events belongs to the separate video workstream.

`event_type` represents the owner's verified Aqara automation mapping. It is not
independent face recognition or proof of an individual's authorization.

`reported_at` is preserved exactly as received. ISO timestamps and human-readable Date
text both pass text validation; **calendar validity, timezone, freshness and uniqueness
are not asserted**. Real IFTTT substitution, locale, JSON escaping and timezone still
require a later controlled cloud Dry Run. Do not use this text alone to deduplicate
events or claim the 180-second end-to-end objective. A receipt UUID identifies a delivery, not a camera occurrence. Stage 4 adds optional
[v2 source identity and concurrency rules](event-concurrency.md); current IFTTT v1 stays valid.

## Handler behavior and responses

The Function Compute event wrapper may contain a JSON body string or a base64-encoded
UTF-8 JSON body with `isBase64Encoded: true`. JSON validation happens before creating
Telegram or EDS clients for direct events. The HTTP trigger remains responsible for
access authentication; setting an HTTP header on a local event is not authentication.

| Response | Meaning |
|---|---|
| `405 post_required` | Method is not POST |
| `400 invalid_request` | Malformed wrapper, JSON/base64 or duplicate JSON member |
| `400 invalid_event` | Invalid direct-event schema; `reason` identifies the field/category without echoing input |
| `202 accepted` | Database commit completed; receipt ID and server times returned. EDS is not yet confirmed |
| `409 event_identity_conflict` | Optional v2 ID reused with a different payload; conflict archived, no new work |
| `503 event_store_unavailable` | Receipt could not be confirmed durable; no worker dispatch is attempted |

Example response body (synthetic):

```json
{"status":"accepted","event_id":"00000000-0000-4000-8000-000000000001","received_at":"2026-12-23T12:00:00+00:00","deadline_at":"2026-12-23T12:03:00+00:00","canonical_event_id":"00000000-0000-4000-8000-000000000001","disposition":"queued"}
```

The worker stores `dry_run`, verified completion or uncertainty in PostgreSQL. A later
EDS error cannot change the already-returned HTTP receipt. There is no public status
endpoint yet. An interrupted response/commit may be ambiguous to the caller; retry can
create another receipt. Version 1 has no reliable cross-delivery identity. Stage 4 batches pending compatible
work; optional version 2 provides identity-based deduplication when the sender has a stable ID.

Dry Run is also queued and can send Telegram messages in the worker. Intake sends no
camera-event Telegram/EDS requests. Offline tests replace external clients. No cloud
test or deployment is included in this stage.

## Compatibility and migration

The exact historical command `{"action":"stop-test-desktop","source":"gogol"}`
remains accepted during migration and uses the same deployment flags and targets.
It does not require direct-event fields; it is archived and queued by the same intake path. Remove
that path when retiring the old route in the final migration stage. Adding fields to
the legacy command does not bypass direct-event validation.

The existing IFTTT body containing `ifttt_trigger` and `expected_event` is not accepted
directly. Both its body and destination must eventually change together. Telegram
setup/test commands retain their existing explicit setup-flag gate.

The version-1 event now reaches existing Stop/Unbind logic only through the private
worker. Recovery, time-budget limits, identity handling and notification semantics are
documented in [stage 3](durable-processing.md), [stage 4](event-concurrency.md), and [stage 5](results-and-telegram.md).
