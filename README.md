# CamSecEvent

CamSecEvent is a security automation project for the entrance of the Gogol company accommodation. When the Aqara Camera Hub G3 reports an unrecognized face, the system alerts IT in Telegram and can stop designated Alibaba Cloud EDS desktops and remove their user assignments. A separate workflow archives camera event clips in a private Alibaba Cloud OSS bucket.

## Pilot status

| Feature | Status |
|---|---|
| Aqara unknown-face alert and IFTTT webhook | Verified in the pilot |
| Camera-triggered EDS stop and user unbind | Verified on two Singapore test desktops through the n8n pilot path |
| Telegram text updates | Verified in a private group and direct IT messages |
| Android export detection and OSS video upload | Verified after a manual Aqara download and manual entry of a presigned upload URL |
| Direct IFTTT to Function Compute | Target design. Requires an end-to-end test |
| Automatic clip download, event matching, and URL issuance | Pending |

The pilot source uses deploy-time desktop IDs and Telegram destinations. Start with Dry Run when installing it in a new account.

- [Architecture and scope](docs/architecture.md)
- [Deployment and upload pilot](docs/deployment.md)
- [Test results and troubleshooting](docs/test-results.md)
- [Operations and handover](docs/operations.md)
