# CamSecEvent

CamSecEvent is a security automation project for the entrance of company accommodation. When the Aqara Camera Hub G3 reports an unrecognized face, the system alerts IT in Telegram and can stop designated Alibaba Cloud EDS desktops and remove their user assignments. A separate workflow archives camera event clips in a private Alibaba Cloud OSS bucket.

## Pilot status

| Feature | Status |
|---|---|
| Aqara unknown-face alert and IFTTT webhook | Verified in the pilot |
| Camera-triggered EDS stop and user unbind | Verified on two Singapore test desktops through the n8n pilot path |
| Telegram text updates | Verified in a private group and direct IT messages |
| Android export detection and OSS video upload | Verified after a manual Aqara download and manual entry of a presigned upload URL |
| Direct IFTTT to Function Compute | [One real event passed in Frankfurt Dry Run](docs/real-ifttt-dry-run-20261223.md), including durable processing and Telegram reports |
| Direct intake / worker Stop-only | [Both approved test desktops passed](docs/stop-only-preflight-20261223.md); Dry Run restored, temporary permission removed |
| Real Aqara → direct Function Compute → Stop | [Timed test on the second approved desktop passed](docs/real-aqara-stop-trial-20261224.md#timed-camera-round--second-test-desktop): 23.66 seconds from receipt; approximately 25 seconds from video event with owner-reported clock offset |
| Android old-event download and matching | Known-face and unknown-face samples verified locally; [rendered-list boundary and coverage limits](docs/android-archive.md#rendered-day-list-boundary-local-adapter); unattended archive and URL issuance remain pending |

The pilot source uses deploy-time desktop IDs and Telegram destinations. Start with Dry Run when installing it in a new account.

- [Architecture and scope](docs/architecture.md)
- [Deployment and upload pilot](docs/deployment.md)
- [Test results and troubleshooting](docs/test-results.md)
- [Operations and handover](docs/operations.md)
- [Direct webhook migration: stage 1](docs/direct-webhook-migration.md)

- [Direct IFTTT event contract v1](docs/direct-event-contract.md)

- [Durable intake and private worker (stage 3)](docs/durable-processing.md)

- [Duplicate deliveries and concurrent events (stage 4)](docs/event-concurrency.md)

- [Verified EDS results and durable Telegram reports (stage 5)](docs/results-and-telegram.md)

- [Dry Run deployment and direct IFTTT test plan (stage 6, historical plan)](docs/dry-run-deployment-plan.md)

Current state after the controlled Stop-only tests: both Functions are back in Dry Run, IFTTT is disconnected, and Aqara remains off. The old n8n workflow is inactive. Unbind and unattended video automation are not production-ready.

- [Production readiness plan and next local stage](docs/production-readiness-plan.md)

- [Versioned target policy: local implementation and migration gate](docs/versioned-target-policy.md)

- [Deadline and uncertain-result handling: local stage 2](docs/deadlines-and-uncertainty.md)

- [Security and operations readiness: local stage 3](docs/security-and-operations.md)

- [All-event archive pipeline and Android adapter boundary: local stage 4](docs/android-archive.md)
