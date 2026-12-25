# Stage 4 — face-event archive and Android automation boundary

Current owner scope: **known-face and unknown-face videos only** from Gogol, selected through the Face view/filter. Camera/automation settings remain owner-managed on the administrator iPhone. The earlier all-category goal is superseded for new archive ingestion; existing evidence is not deleted.

Current local status (2026-12-25): the guarded USB-host Aqara reader/exporter is implemented, and supervised old known-face and unknown-face samples were downloaded, matched and staged locally. The adapter now verifies the end of a **rendered day-list snapshot** and reconciles it with observed page records. **Unattended operation and complete provider-side camera history remain unproven.** Results keep `cloud_history_complete=null`; inventory completion does not mean every video was exported. OSS transport code exists but was not enabled or exercised in these device trials. No deployment, source activation, EDS call or access to the previous application's database occurred. The milestone sections below preserve the earlier findings and their later resolutions.

Owner-provided device evidence: Redmi 14C, Android 16, Xiaomi HyperOS 3.0.307.0, Aqara Home 6.4.8. The App info screenshot shows “Pause app activity if unused” enabled. In a future authorized device window, review that setting, storage access, background execution, power management, login persistence and restart/unlock behavior. Being plugged in is not proof that a background process survives. No screenshots or private device identifiers are copied into Git.

## Independent flows

```mermaid
flowchart LR
  I[Unknown-face IFTTT receipt] --> Q[Existing action queue]
  Q --> P[Asynchronous archive projector]
  S[USB-host Face event reader] --> A[Android SQLite spool]
  A --> E[Guarded local Aqara exporter]
  E --> C[Stable clip snapshot]
  A --> R[Separate archive API and catalog - not deployed]
  C --> O[Scoped private OSS PUT - disabled]
  O --> V[Server verifies actual bytes]
  V --> R
```

The critical action queue never waits for video or imports archive modules. `archive_maintenance.handler` projects every existing security receipt asynchronously, in batches of 100, with idempotent source-row references. Projection preserves raw event metadata but marks it `needs_review`: an IFTTT receipt or notification time is not a verified video occurrence ID. It does not guess a link to a phone event. Each duplicate security receipt is retained. The source must cover both known and unknown faces; the existing unknown-face applet cannot supply both categories.

## Contracts and identity

`function/archive_contract.py` defines a strict version-1 event document:

```json
{
  "schema_version": 1,
  "source_event_id": "source-occurrence-example",
  "camera": "Gogol",
  "event_type": "known_face",
  "occurred_at": "2026-12-24T10:00:10Z",
  "clock_uncertainty_seconds": 1,
  "clip_expected": true
}
```

New ingestion accepts only `unknown_face` and `known_face`. Unknown timestamps/clock uncertainty may be null; metadata is still retained, but automatic clip confirmation is blocked. The adapter must supply a stable occurrence identity from the source or a validated durable mapping. A new random ID per poll, notification text alone, filename, rounded minute or nearest timestamp is insufficient. Non-face categories are outside the current scope and rejected; never relabel them as a face event or an EDS command. Metadata-only events explicitly use `clip_expected=false`.

The export sidecar supplies the same source identity and camera, aware `started_at` / `ended_at`, and `identity_basis=source_event_id`. The agent computes `sha256` and `size` from a private stable copy. Clips must be nonempty, at most 256 MiB, and cover a positive duration of at most 180 seconds; the entire event-clock uncertainty interval must be inside that interval. These are metadata/byte checks, not a media decoder or visual proof: a future device adapter must verify that its exported interval and source ID are genuine. Incorrect/ambiguous mappings fail rather than selecting a convenient clip. Existing bytes are copied without media generation or reconstruction.

Each archive API delivery receives a durable receipt. Exact identity retries point to the same event; changed metadata for that identity is preserved as a conflicting receipt and quarantines the event. A second conflicting clip is refused. Events from different source namespaces are not automatically merged. A real-source mapping audit is required before claiming end-to-end correlation.

## Android spool and adapter contract

`android/archive_agent.py` requires Python 3.11 or newer and uses only the standard library plus the two pure contract modules from `function/`. Keep this repository layout when copying the candidate later. SQLite WAL and FULL synchronization preserve jobs, conflicts, source cursor and scan alerts. A Linux advisory runner lock excludes a second active daemon and releases on process exit. Call programmatic bridge/transport methods inside `spool.exclusive()` too.

The CLI is deliberately offline, with no live-upload flag:

```sh
python android/archive_agent.py --spool /private/project-spool --inbox /private/project-inbox
# Continuous local scanning, still no network:
python android/archive_agent.py --spool /private/project-spool --inbox /private/project-inbox --watch
```

Use new project-owned directories; never point the spool at existing application data. The adapter atomically writes `<opaque>.event.json` containing the event document, followed by `<opaque>.clip.json` containing `{"file":"export.mp4","evidence":{...}}`. The file must be a direct non-symlink child of the inbox. It must remain unchanged across a six-second observation interval before being copied, hashed and committed. Malformed manifests leave durable scan alerts without blocking other files; originals remain for review. Partial copies are not acknowledged. An interrupted copy is retried. At least 512 MiB free space plus clip size is required; storage pressure preserves the queue. There is no automatic deletion of exports or spool files in this stage, so capacity monitoring and a reviewed cache-cleanup policy remain required.

`ExportBridge.poll(source, exporter)` supplies the automation orchestration boundary:

- `source.page(cursor, 100)` returns validated event documents and the next cursor. Every event commits before the cursor advances; a crash can repeat a page without silently skipping it. Source outage/login expiry raises a durable alert.
- `exporter.export(event)` returns a completed path plus identity/time evidence. It must be idempotent: reuse a completed export during settling/restart rather than re-downloading on every poll. Bound its runtime and report login, permission, navigation or export failure explicitly. Up to 20 queued exports are attempted per poll; failures remain queued.
- No concrete Aqara source/exporter is supplied. UI selectors, private endpoints and notification coverage have not been verified for Aqara Home 6.4.8. The CLI reads manifests; it does not press Download in Aqara.

`HTTPSArchive` and `Spool.run_once(transport)` implement the transport boundary for a future authorized runner. API TLS must validate, redirects are refused, OSS host and exact object path must match reviewed configuration, expired grants are refreshed on retry, and signed URLs stay out of SQLite/logs. Metadata receipt commits before upload. Network/unknown results retry the same immutable object key with exponential backoff capped at one hour; after 12 failures the job needs review. No local completion is recorded until the server confirms `archived`. Missing clips alert after ten minutes and remain recoverable. A successful PUT alone never clears the job. Local retry/clock tests do not certify Android process survival or source clock synchronization.

## Server, OSS and permissions

Migration `006_archive.sql` adds separate catalog and delivery-receipt tables only in CamSecEvent. `archive_intake.handler` is a separate POST API with a separate `CAMSEC_ARCHIVE_TOKEN`, the same bounded auth/rotation checks as ingress, and a server-bound `ARCHIVE_DEVICE_ID`. A request cannot choose another device, bucket, object key or desktop. `ARCHIVE_DATABASE_URL` is separate from runtime action credentials. Future grants should cover only required archive-table operations, plus SELECT on `camera_events` for the private projector; no policy publication, action-queue writes or EDS permissions. Keep an explicit EDS deny. Split projector and public API roles further before release if they share the packaged code. The older offline action-release lint does not certify these new archive roles.

`ARCHIVE_UPLOAD_ENABLED=false` is the default. Metadata can be staged in Dry Run, but no provider is constructed and no signed URL, OSS call or archived success is issued. Upload authorization uses server-generated `archive/v1/<archive-uuid>/<sha256>.mp4` keys. The OSS SDK is pinned in requirements. Its adapter issues a five-minute PUT with private ACL, AES256 server-side encryption, content type, expected hash metadata and forbid-overwrite. The phone supplies Content-Length; **the presigned URL is not a server-enforced upload-size quota**. Apply independent admission/rate/cost limits before release.

The verifier reads actual object bytes and compares their size and SHA-256, plus encryption and private ACL. A metadata hash or ETag alone is not accepted. This full read has cost and timeout implications; benchmark representative clips and assign capacity limits before production. Public bucket ACLs and enabled/suspended bucket versioning are refused; a separately reviewed never-versioned private archive bucket is required. Additional bucket policies and Block Public Access must also be verified: ACL checks alone are not an effective-access audit. No viewer endpoint or public listing is added; viewing remains through separately authorized private OSS access.

OSS URLs can be reused during validity; the client retries one key and reconciles an already-existing object. Forbid-overwrite is important here and does not apply to versioning-enabled buckets. See the official [presigned upload documentation](https://www.alibabacloud.com/help/en/oss/developer-reference/upload-an-object-using-a-signed-url-generated-with-oss-sdk-for-python-v2) and [versioning behavior](https://www.alibabacloud.com/help/en/oss/user-guide/overview-78/). An already confirmed archive returns its existing acknowledgement without issuing another upload grant. Never send URLs or footage in Telegram reports by default.

## Retention and operations

The catalog records a 90-day retention deadline from first successful verification; retries do not extend it. `retention_preview()` is read-only and lists eligible object keys, including previously archived objects later flagged for identity review. It does not delete anything. `config/archive-lifecycle.example.xml` is a **disabled**, prefix-scoped 90-day OSS lifecycle candidate. No lifecycle rule was applied. OSS lifecycle uses last modification time and runs asynchronously, whereas the catalog deadline uses verification time; align this distinction with the approved retention policy. Do not promise deletion at an exact second. Confirm backup copies, local spool retention, lifecycle completion monitoring and any legal hold separately. Metadata/audit retention is independent. See [OSS lifecycle timing](https://www.alibabacloud.com/help/en/oss/user-guide/lifecycle-rules-based-on-the-last-modified-time).

The private maintenance tick projects security receipts and marks missing clips, returning status counts. Schedule it only after deployment approval. Queue age, stalled uploads, source silence, scan alerts, source cursor lag, device heartbeat, retry exhaustion, disk pressure and lifecycle completion need production alerts and ownership. There is no deployed scheduler, remote device heartbeat sender or notification integration for these new metrics. Pause the archive runner/upload gate to contain failures without disrupting immediate action processing; retain queued metadata and clips. Do not replay EDS actions to repair an archive.

## Local acceptance and remaining device gate

Tests cover all categories, metadata-only/unknown clocks, duplicate/conflicting IDs, no nearest-time matching, clip bounds, stable/partial copies, restart persistence, source/logout/export failures, malformed manifests, disk pressure, expired/wrong-host URLs, transfer retry, integrity failure, runner exclusion, Dry Run provider isolation, authenticated API isolation, catalog projection, retention preview/idempotence and a synthetic phone → catalog → object verifier round trip. All external calls are mocks; the PostgreSQL runner uses a disposable network-isolated container and performs dump/restore. Synthetic bytes are not a real MP4 decode test.

Before any device automation milestone is accepted:

1. With sources still off, inspect the actual Event Videos screens and supported export/source interfaces on the provided phone. Establish stable occurrence identity, clock mapping and all-event coverage, including missed notifications and events without clips. If no reliable source is available, record the blocker rather than substituting notification timestamps.
2. Implement and locally fixture-test the concrete source/exporter adapter against those observed interfaces, with bounded actions and explicit logout/navigation failures. Review any added Android permissions with the owner. Do not guess selectors or automate account changes.
3. In an approved device-only pilot, test reboot/unlock, network loss, app restart/logout, permission revocation, background suspension, overlapping events, partial exports and storage pressure. Compare the source inventory with durable receipts and clips; every omission must be visible.
4. Separately approve archive-only Dry Run deployment, migrations/grants, bucket-access/retention/cost review, authenticated transport and alert delivery. Start with synthetic approved clips and no EDS access.
5. Only after those gates, enable unattended archive with a reviewed all-event coverage/latency criterion. Stage 4 currently prepares the local pipeline; it does not certify complete unattended archive or production readiness.

Local validation result: **172 tests passed** using the project validation environment. The isolated PostgreSQL dump/restore passed with nonempty camera evidence, an archive event and its receipt; all public table rows and column definitions matched. Compile checks, dependency consistency and `git diff --check` passed. No real device, OSS or EDS traffic was exercised.


## USB device inspection — 2026-12-24

ADB read access succeeded on the owner's Android phone after a USB port change. Aqara Home 6.4.8 is installed. Existing project exports can be listed and copied; one existing MP4 was checked locally for actual duration/size. Its creation-time metadata differs from the time encoded in its filename, so neither is treated as a verified event/clip timestamp. No phone export, new event, OSS upload or EDS operation was triggered during this inspection.

The foreground Video Event History page currently displays an empty-result message. UIAutomator sees a WebView container without its text or controls; no WebView debugging socket was exposed. This does not establish that the camera has no events. An attempted tap on the visible view selector was rejected with `INJECT_EVENTS`; no click succeeded. The owner must enable the separate USB debugging (Security settings) option and restart/unlock the phone before interactive inspection can continue, as described in the [scrcpy prerequisites](https://github.com/Genymobile/scrcpy#prerequisites). This is an Android input permission requirement, not an Aqara automation change. No helper APK was installed because the blocker is not a missing APK.

`android/aqara_device.py` now supplies the read-only ADB boundary: one explicitly authorized device, sanitized bounded failures, unique UI dump paths so a failed dump cannot return a stale page, foreground package checks and private capture directories outside Git. Export reads are restricted to the project's camera folder and MP4 filename pattern. Copies verify file attributes and hashes before/after transfer plus the local hash, catching same-name replacements. It does not implement clicks, scrolling or source-event matching, and always reports `automatic_export_ready=false`. Raw screenshots, XML and the sampled existing clip remain outside Git in private local evidence storage.

Remaining blockers: input permission, reliable access to the WebView's visual/semantic content, observed Face-filter state, list pagination/end detection, and a verified event-to-file/clock mapping. The native source/exporter adapter and unattended restart acceptance are not complete. Do not enable an automatic run or infer readiness from a successful ADB connection.

Device-boundary validation: **181 local tests passed**, including failed/stale UI dumps, unauthorized/multiple devices, private path constraints, transfer replacement and the face-only contract. The disposable PostgreSQL backup/restore passed. This is local validation, not a successful unattended device export. The last read-only helper invocation returned `inspection_blocked`; it did not report automation readiness.

## UHID USB pilot — 2026-12-24 (supersedes input blocker above)

**No SIM or Xiaomi USB debugging (Security settings) was needed for this pilot.**
The official scrcpy 5.2 server successfully created an absolute UHID touch device
on the Redmi 14C. Taps and scrolling navigated Aqara Home 6.4.8, selected the
existing Face filter, switched to List view, opened an old unknown-face event,
and downloaded its existing MP4. Camera automations were not enabled or edited.
There were no EDS calls, deployment, OSS uploads or changes to the previous app/database.

The official Linux archive was downloaded outside the repository from the
[5.2 release](https://github.com/Genymobile/scrcpy/releases/tag/v5.2) and checked
against the release SHA-256:
`b5a13b73dd82d39dd2816b68e28c2f1ef8944d116b29b21b7f0ffd4cda174a9d`.
`android/aqara_uhid.py` separately pins the server artifact SHA-256. No APK,
root operation, SIM/account setting, or global input permission was installed.
The implementation uses the official server's
[UHID control-message format](https://github.com/Genymobile/scrcpy/blob/v5.2/server/src/main/java/com/genymobile/scrcpy/control/ControlMessageReader.java).
Audio/video streaming and clipboard synchronization are disabled. Each session
owns a unique temporary jar, socket and ADB forward and removes those resources
on exit; it never kills the shared ADB server or removes unrelated forwards.
The reviewed coordinate profile is portrait 720 × 1640; other profiles need
validation before use. The transport is a USB-host component, not an Android
background service or a claim of phone-only unattended readiness.

Observed results:

- The loaded List view exposes semantic WebView event cards. Ten loaded rows
  were readable, including offscreen rows; this is **not** proof of total coverage.
  XML also contains hidden menus and clipped thumbnails. `android/aqara_ui.py`
  reads the observed card structure, filters the configured camera and refuses
  hidden, clipped, duplicate or stale click targets. An arbitrary named title
  is not automatically classified as known-face. No random occurrence IDs or
  timezone offsets are invented from the list's time-of-day strings.
- The old-event export produced exactly one new file. The filename on that
  event's Share sheet matched the downloaded file; no recipient was selected
  and nothing was shared. A private local copy passed before/after file/hash
  checks: 3,162,490 bytes, ffprobe duration 29.931 seconds. These are existing
  camera bytes, not generated media. Raw screenshots/XML/video and device
  identifiers remain outside Git.
- `capture_download()` was also run on that observed export. It requires an
  explicitly observed Share filename, detects concurrent exports/deletions,
  waits for six seconds of stable attributes/hash, verifies the pull, and writes
  a private local evidence receipt. An unchanged replacement is inconclusive.
  Its receipt is deliberately not an uploadable archive manifest: canonical
  event identity and clip start/end remain null, `upload_ready=false`.
- The player's `AlbumActivity` repeatedly returned no valid UIAutomator root,
  even though its screenshot and UHID input worked. Supervised visual navigation
  succeeded; `ListReader.download()` therefore fails closed with
  `player_selector_not_verified`. There is no blind coordinate download loop.
- The foreign Share chooser correctly stopped the Aqara-only input guard.
  It was dismissed under supervised inspection. The temporary sessions and
  ADB forwards were cleaned up after the pilot.

**Still required before claiming a complete adapter:** a tested player-screen
reader/action guard (semantic or validated visual), known-face classification
fixtures, date/calendar and timezone evidence, durable event-to-file identity,
clip timing evidence compatible with the archive contract, bounded incremental
pagination with an explicit incomplete-scan result, and the restart/offline/
background acceptance tests above. Reaching a repeated page or loaded-row limit
must not advance a complete-coverage watermark. Do not enable unattended export
or upload based on this pilot. The SIM requirement is no longer the blocker.

UHID pilot validation: **197 local tests passed**, including 24 device/UHID/UI
boundary tests; disposable PostgreSQL dump/restore passed with matching public
rows/columns. `git diff --check` passed. This does not substitute for the remaining
unattended-device acceptance tests. The only live media operation in this pilot
was the owner's authorized old-event download/local copy; upload remains off.

## Local adapter implementation — playback, traversal and binding

This section supersedes the earlier missing-player-driver description. The
USB-host adapter now has a local-only entry point, `android/run_aqara_archive.py`.
It defaults to inventory; `--download` explicitly enables old-event downloads
and private local staging. It has no OSS transport, EDS client or deployment
operation. Start on the English Video Event History List view with **only Face**
selected. The administrator continues to manage camera automations separately.

The reviewed profile is Aqara Home 6.4.8, portrait 720×1640. `aqara_playback.py`
checks native player activity, three control icons, OCR text, full displayed date,
time, room and camera twice before acting. `aqara_visual.py` checks fresh pixels
for list/calendar/filter navigation. The WebView accessibility tree was observed
to remain stale after visible navigation: XML alone must never authorize a list
or calendar tap. A small read-only stock-UIAutomator helper supplies native Share
text and a supplementary filter selection check; it neither installs an APK nor
grants input permissions. Its source and build hash are verified before use.

Traversal uses explicit inclusive date ranges (at most 90 days per run), overlapping
scrolls and bounded page/event/time budgets. Every observed page is journaled in
local SQLite before scrolling. A repeated page, missing end marker, low-confidence
metadata, changed source label or duplicate same-second observation makes that
date incomplete. Completion requires two explicit matching terminal observations,
plus every observed event exported in download mode. The verified top banner is
required for this profile; a customized layout without it fails closed. An
interrupted scan restarts from each date's head and reuses hash-verified staged
bindings. It never equates a lazy-loaded row count with all camera history.

Matching requires the filename exposed by the **same selected event's native Share
sheet**, followed by a guarded return to that player and Download. No Share
recipient is selected. The downloaded file must be the sole new/changed candidate,
stable for six seconds, and pass before/after transfer hash/size checks. ffprobe
checks an actual video stream and duration in (0,180] seconds. Replaced files with
unchanged evidence remain inconclusive; nearest-time matching is not used.

The archive v2 contract records this UI binding explicitly. Stable asset identity
is camera plus observed Share filename; the displayed source date/time, list title,
player title and room remain separate provenance. List and player labels were
observed to disagree, so both are retained. Known/unknown classification is based
on the source player label under the verified Face filter, never analysis of a
person's appearance. A changed binding for the same asset is a conflict.
`occurred_at`, timezone uncertainty and clip start/end stay null until verified;
file creation time and filename digits are not substitutes. Duration and byte hash
are measured independently. Existing v1 clock/evidence rules remain enforced.

Build the reader offline with `scripts/build_aqara_reader.py --r8 <pinned-r8.jar>
--output <private-build-dir>`. The script verifies the official R8 artifact hash;
JDK/javac are host prerequisites. Install `android/requirements-host.txt` in the
project validation environment, and use the reviewed private Tesseract extraction.
The CLI requires explicit paths for reader build, pinned scrcpy server, OCR root,
approved camera export directory and a mode-0700 private root **outside Git**.
Use `--help` for arguments. Do not store raw frames, XML, names, device identifiers
or video files in the repository.

This implementation is not an unattended production certification. Live acceptance
still requires complete source-count reconciliation over representative days,
known/unknown export fixtures, verified source timezone, app/phone restart,
offline/reconnect, lock-screen, permission loss and storage-pressure exercises.
Archive upload, OSS lifecycle/access review, deployment and enabling sources remain
separate gates. All work in this stage keeps uploads disabled and makes no EDS calls.

### Observed local acceptance result for this implementation

A real existing unknown-face event was opened with its date/time/camera checked
against the list. Its native Share filename was read without selecting a
recipient. The Android 16 chooser exposes `com.android.intentresolver:id/closeButton`
with description `close`; dismissal and the same player metadata were verified.
Download then produced a verifiable local capture: **3,223,383 bytes, 29.954 seconds**.
The v2 binding passed validation and the private SQLite spool moved from `settling`
to `ready`. No upload transport was constructed or executed. The private sample
and manifest are outside Git. This is a supervised old-event binding test, not a
successful full-day unattended export run.

The device pilot exercised multiple lazy-loaded pages and found clipped top cards,
OCR-sensitive timestamps, an `Automation recording` subtitle and delayed Share
preparation. The adapter now handles those observed cases with explicit guards.
Pages without an overlapping event key stop as incomplete, protecting against
scroll/fling gaps. Share preparation has a bounded wait rather than repeated taps
while the preview is loading. Full-day inventory/export reconciliation and a
known-face end-to-end capture remain acceptance gates; the UI must not be called
fully unattended-ready on the strength of this one capture.

Validation after these changes: **232 local tests passed**, including 58 Aqara
adapter/device tests. The disposable PostgreSQL backup/restore matched all public
rows and column definitions. Python compile checks, dependency consistency and
`git diff --check` passed. These local tests do not substitute for the outstanding
real-device coverage gates. No deployment, EDS request, OSS upload or source
activation was performed.

End-of-list inspection stopped at an unchanged page with the oldest visible card
at 08:26:19 on the inspected date. **No explicit end-of-results marker appeared.**
Consequently the current profile deliberately cannot certify a nonempty day's
complete coverage from that observation: it returns incomplete on a stall. The
only reviewed terminal text currently enabled is the empty-result message.
Resolving a trustworthy nonempty-list completion signal (or an independently
reconciled source count) is still required. A stationary page is not that signal.

### Follow-up USB preflight — 2026-12-25

The device was authorized and one complete frame was read, but subsequent frame
transfers ended early while ADB reported process success. The device then vanished
from ADB; the host USB log recorded a descriptor error and ADB recorded read/write
timeouts. A host-only retry using the alternate documented USB backend also
failed; the original backend was restored. This does not establish whether the
cable, port, device or host driver is the root cause. No camera automation, EDS,
OSS upload or deployment operation was performed. Aqara was brought to the front,
but the requested known-face and end-of-list trials did not run.

`AqaraDevice.screen()` now requires a complete PNG terminator, valid PNG structure
and successful full decoding within the pixel/byte bounds before returning a
frame to OCR/action guards. Truncated transfers are a sanitized device failure,
not an accepted frame. **60 Aqara-focused local tests passed**, including successful
ADB exits with truncated/corrupt frame payloads and exact preservation of a valid
frame. This is a local regression result, not device acceptance. Resume the trials
only after stable USB transfers are observed.

### Known-face device acceptance — 2026-12-25

Moving the direct USB connection to another physical port allowed three complete
frames and the subsequent navigation/export trial to finish without a USB drop.
This establishes a successful session, not a general diagnosis of the old port.

The Face-only filter and the selected historical date were verified. A previously
observed known-face clip was located through the event list. Its player label,
full displayed date/time, room and camera were checked; the list's different label
was retained as separate provenance. The native Share filename was read, the
chooser closed without a recipient, the same player re-verified and Download
performed. `Exporter.export()` then verified the exact downloaded asset, its
before/after hash and size, actual media duration, and return to the same list day.
The resulting v2 manifest classified the source event as `known_face`.

The private local Journal/Spool binding reached `ready`; `Journal.existing()`
re-read and verified the staged bytes. **3,192,466 bytes; 29.893 seconds**. The
manifest, hash, labels and clip remain in private local evidence outside Git.
No upload transport was run, and no OSS, EDS or deployment operation occurred.

One initial attempt safely stopped while Android had focused the Share activity
but had not yet exposed its accessibility window. The reader now retries only
that missing-window read within a deadline, using a fresh request each time.
Foreign focus changes and other errors still stop immediately. The successful
retry was supervised; it does not certify a full unattended day scan.

### Rendered day-list boundary (local adapter)

The nonempty **rendered list** now has a bounded boundary check. The reviewed main
scroll container exposes `ACTION_SCROLL_FORWARD` while forward scrolling is
available and omits it at its rendered end. These native flags can lag behind
pixels, so they are only a candidate signal. The adapter also requires the last
native card to equal the last fully visible OCR card, a reverse gesture that
visibly changes the page, return to the same tail/source inventory, and two fresh
settled readings. An ignored gesture, changed inventory or late page prevents
completion. The read-only helper exposes action flags and refreshes each node;
it does not perform accessibility actions or change app settings.

On completion the scanner compares **every distinct observed event key and title**
against all cards in that rendered native inventory. Any missing or changed row
keeps the scan incomplete. The local journal retains the boundary evidence, count,
digest, source rows and page observations. Overlap checks still apply to normal
page traversal. The calendar's filled selected-day rectangle is distinguished
from blue date digits/dots, which otherwise shifted the selection center after
the date changed on the phone.

Results explicitly report `coverage_scope=rendered_day_snapshot` and
`cloud_history_complete=null`. This supersedes the earlier inability to recognize
a nonempty rendered-list boundary, **not** the lack of an independent provider-side
history count. It does not prove all cloud records exist in the app, or certify
complete video export merely from an inventory pass. Do not advance an immutable
provider-history watermark from this signal; rescan the requested lookback dates
to reconcile late arrivals. A full unattended export/retention/offline acceptance
remains a separate gate.

The native action model is documented by Android's
[AccessibilityNodeInfo](https://developer.android.com/reference/android/view/accessibility/AccessibilityNodeInfo).
Only the observed Aqara profile and container are accepted; unsupported layouts
or missing action data fail closed.

### Full-day inventory acceptance — 2026-12-25

The production CLI's inventory-only path completed a fresh scan of the selected
historical day, from verified Face filter/calendar/head to boundary reconciliation:
**48 distinct events in 48 recorded pages**, matching all **48 native rendered
cards** by event key and normalized title. The persisted boundary proof records
reverse movement, return and two settled reads. Result: `inventory_complete`,
`coverage_scope=rendered_day_snapshot`, `cloud_history_complete=null`. Elapsed time
was approximately **510 seconds**; this is an archive inventory scan, independent
of the security action's 180-second deadline. It did not export all 48 videos.

**249 local tests passed**, including **75 Aqara-focused tests**. Disposable
PostgreSQL backup/restore, Python compilation, dependency consistency and
`git diff --check` passed. The read-only Java helper was rebuilt from its checked
sources. Owned temporary device helpers and ADB forwards were absent after exit.
See the [sanitized acceptance record](evidence/android-local-archive-20261225.json).
