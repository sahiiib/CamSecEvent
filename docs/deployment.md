# Deployment

The direct Frankfurt intake/worker deployment is active in Dry Run. PostgreSQL stores events and outcome reports; the old n8n workflow is inactive. After the authorized manual Stop-only trials, IFTTT is disconnected and Aqara remains off. See [current results and rollback](stop-only-preflight-20261223.md), [Frankfurt deployment](frankfurt-dry-run-deployment.md), and the [historical stage-6 plan](dry-run-deployment-plan.md).

The Singapore/n8n instructions below document the original pilot, not the current deployment procedure. Never restore its live flags blindly. The owner retains IFTTT's Telegram action as a trigger notification; verified completion comes from Function Compute.

## Aqara and IFTTT

1. In Aqara Home, associate the camera with its home and verify remote notifications. In Signal Management, select **Unknown face detected** for the Gogol automation. Register authorized faces with the designated operator.
2. Bind the Gogol applet to that signal. The original motion-detection template was repurposed during the pilot, so check the Aqara-side signal and validate against familiar faces and movement without a face.
3. For the verified pilot, forward the IFTTT event to the n8n webhook and have the HTTP Request node call Function Compute. To test the proposed direct route, use IFTTT Webhooks **Make a web request** with the Function Compute HTTPS URL, POST, application/json, and an Authorization header with the configured Bearer token.
4. The historical n8n pilot uses this command body when calling Function Compute.

```json
{"action":"stop-test-desktop","source":"gogol"}
```

The direct intake also accepts the [direct event contract v1](direct-event-contract.md).
The Frankfurt deployment accepts v1. IFTTT already points directly to its authenticated HTTPS trigger; reconnect only in the next approved test window.

The [stage-4 concurrency candidate](event-concurrency.md) retains v1 and supports an
optional v2 source-event ID. Do not switch IFTTT to v2 until a genuine stable occurrence
ID is available. Apply migrations 002 and 003 after 001 before using this code;
these migrations are installed in the dedicated Frankfurt database.
[Stage 5 result and notification prerequisites](results-and-telegram.md) describe new
table permissions, per-recipient reporting and success verification.

## Function Compute and RAM

Before replacing the pilot deployment, follow the
[stage 1 backup and configuration procedure](direct-webhook-migration.md).
The repository already uses environment-based desktop targets, while the reviewed
pilot deployment uses fixed IDs. Prepare code and environment together; do not deploy
with the old environment alone. A sanitized reference is provided in
[`function/deployment.env.example`](../function/deployment.env.example).

Create a Singapore Event Function with the Python 3.10 runtime used by the pilot, handler `index.handler`, and an HTTPS POST trigger protected with **Opaque Bearer Authentication**. The current architecture requires separate intake/worker functions and a durable PostgreSQL store; follow [stage 3 prerequisites](durable-processing.md) before deployment. Package all `function/*.py` files at the root of the deployment ZIP. Install from `function/requirements.txt` into the ZIP staging directory in a Linux environment matching the Function Compute runtime and architecture. The combined-stop pilot used a 150-second function timeout and a roughly 90-second EDS state-check loop.

| Variable | Purpose |
|---|---|
| `EVENT_DATABASE_URL` | Private durable PostgreSQL connection string; required for receipt and worker |
| `EVENT_WORKER_FUNCTION`, `EVENT_WORKER_QUALIFIER` | Private worker name and reviewed alias/version for Async dispatch |
| `EDS_PRIMARY_DESKTOP_ID` | Approved Singapore test desktop for Stop-only or combined mode |
| `EDS_SECONDARY_DESKTOP_ID` | Second distinct approved Singapore test desktop for combined mode |
| `EDS_STOP_ENABLED` | Set to `true` to enable cloud changes after Dry Run |
| `EDS_UNBIND_ENABLED` | Set to `true` to run Stop plus user unbind for the two configured desktops |
| `GOGOL_TELEGRAM_BOT_TOKEN` | Telegram bot token from the approved secret store |
| `GOGOL_TELEGRAM_GROUP_ID` | Private operations group chat ID |
| `GOGOL_TELEGRAM_OWNER_ID`, `GOGOL_TELEGRAM_ALI_ID` | Direct operator and IT chat IDs |
| `GOGOL_TELEGRAM_SETUP_ENABLED` | Temporary setup and messaging-test actions. Enable only while using them |
| `GOGOL_TELEGRAM_GROUP_TITLE`, `GOGOL_TELEGRAM_IT_USERNAME` | Optional selectors for chat discovery |

Use a dedicated Function Compute execution role trusted by `fc.aliyuncs.com`. The initial stop-only test used `ecd:StopDesktops`. The combined pilot also required `ecd:DescribeDesktops` and `ecd:ModifyEntitlement`. Verify the permissions against the Alibaba policy reference for the account, including the actions whose resource scope requires a wildcard. The request contains no desktop IDs. The approved IDs are supplied by deployment configuration. The function obtains temporary credentials from its execution role.

Add the bot to the private operations group and have each direct recipient open the bot and tap Start. Confirm text delivery with Dry Run. The optional setup actions use `telegram-setup` or `telegram-test` in the same JSON envelope. Chat discovery can use a group message such as `/gogol_setup@YOUR_BOT_USERNAME`. Disable the setup flag after storing the confirmed destinations.

## Android to Alibaba OSS

1. Create or select a private OSS bucket in Frankfurt (`eu-central-1`) with Block Public Access enabled. The pilot used Standard storage and LRS.
2. Install Termux and Python, then grant shared storage access with `termux-setup-storage`. In Aqara Home, open **Event Videos** and download one sample. Check the folder in Files. A pilot device used `~/storage/dcim/AqaraHome/Camrea/<camera-id>`. Preserve the device's actual spelling and identifier.
3. Run the script and export one **new** clip after `READY`.

```bash
pkg install python
termux-setup-storage
python "$HOME/storage/downloads/gogol-oss-pilot.py" \
  --folder="$HOME/storage/dcim/AqaraHome/Camrea/<camera-id>"
```

4. Issue a 15-minute private presigned PUT URL in Alibaba Cloud Shell. Run the example below with the existing Cloud Shell temporary STS environment and an identity authorized for `oss:PutObject` on the target object. Replace `GOGOL_OSS_BUCKET` with the private bucket name.

```bash
(
  set -e
  export GOGOL_OSS_BUCKET='REPLACE_WITH_PRIVATE_BUCKET'
  pilot_dir=$(mktemp -d)
  python3 -m venv "$pilot_dir/venv"
  "$pilot_dir/venv/bin/python" -m pip -q install alibabacloud-oss-v2
  "$pilot_dir/venv/bin/python" - <<'PY'
from datetime import timedelta
import os
from uuid import uuid4

import alibabacloud_oss_v2 as oss

cfg = oss.config.load_default()
cfg.region = 'eu-central-1'
cfg.credentials_provider = oss.credentials.StaticCredentialsProvider(
    access_key_id=os.environ['ALIBABA_CLOUD_ACCESS_KEY_ID'],
    access_key_secret=os.environ['ALIBABA_CLOUD_ACCESS_KEY_SECRET'],
    security_token=os.environ['ALIBABA_CLOUD_SECURITY_TOKEN'],
)
request = oss.PutObjectRequest(
    bucket=os.environ['GOGOL_OSS_BUCKET'],
    key=f'pilot/gogol-test-{uuid4().hex}.mp4',
    content_type='video/mp4',
)
print(oss.Client(cfg).presign(request, expires=timedelta(minutes=15)).url)
PY
)
```

5. Run the same Termux command with `--upload` and paste the complete URL at its hidden prompt. Export one new test clip after `READY`. Check for HTTP 200 and verify the corresponding object key and byte count in the bucket. Keep the signed URL in the local session.

- [IFTTT Webhooks action fields](https://ifttt.com/maker_webhooks/actions/make_web_request)
- [Function Compute Bearer authentication](https://www.alibabacloud.com/help/en/functioncompute/enable-bearer-authentication-for-an-http-trigger)
- [Alibaba Cloud Function Compute execution role](https://www.alibabacloud.com/help/en/functioncompute/grant-function-compute-permissions-to-access-other-alibaba-cloud-services)
- [Alibaba OSS SDK Python V2 presigned upload](https://www.alibabacloud.com/help/en/oss/developer-reference/upload-an-object-using-a-signed-url-generated-with-oss-sdk-for-python-v2)
