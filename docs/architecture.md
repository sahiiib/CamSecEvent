# Architecture and scope

## Verified alert and desktop pilot

```mermaid
flowchart TD
    A["Aqara G3 unknown-face event"] --> I["IFTTT Gogol applet"]
    I --> N["n8n pilot webhook"]
    N --> F["Alibaba Function Compute in Singapore"]
    F --> E["Two designated EDS test desktops"]
    F --> T["Private Telegram group and IT directs"]
```

The Aqara event label is the camera's assessment of an unrecognized face. It can occur when an authorized face is absent from the library or is difficult to recognize. The pilot runs against designated test desktops.

Function Compute checks the HTTP method and exact event payload. Dry Run reports receipt without calling EDS. With both action flags enabled, the function describes the two configured desktops, requests a shutdown where appropriate, waits for Stopped, and then clears desktop user assignments through ModifyEntitlement. It checks for an empty assignment list and a completed assignment state before reporting success. Partial or unconfirmed results are flagged for manual IT follow-up. The bot reports desktop display names and users confirmed removed.

The target alert path goes directly from IFTTT to the Function Compute HTTPS trigger. IFTTT can send the existing JSON body and an opaque Bearer authorization header. This direct route was assessed for feasibility and still needs testing. n8n and its public live event page belong to the pilot history. The manager-facing production plan omits n8n, that public page, and Telegram video delivery.

## Verified video archive pilot

```mermaid
flowchart TD
    A["Aqara Event Videos"] --> D["Operator downloads a clip on Android"]
    D --> P["Termux detects the new MP4"]
    U["Short-lived presigned PUT URL"] --> P
    P --> O["Private Alibaba OSS in Frankfurt"]
```

The current Android script handles one new export per launch. It looks for a new camera MP4 in the explicitly selected folder and waits for its size and modification time to stabilize. The upload URL authorizes one object key for a short time. The CLI pilot uses an Alibaba session credential only to issue the URL. Android receives the URL and uploads over HTTPS.

Automated export from a notification, correlation between an export and the exact known or unknown event, ongoing upload URL issuance, and viewer access are follow-up work. The Android upload branch is independent of the EDS alert path. Home Assistant on Proxmox, Matter, and mobile notification capture were explored during design.
