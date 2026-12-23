# Test results and troubleshooting

| Test | Result | Evidence |
|---|---|---|
| Aqara unknown-face notification | PASS | Operator received the camera event notification, including during the accommodation test |
| Real IFTTT event forwarded via n8n | PASS | A camera event reached the workflow and Function Compute during the pilot |
| Function Compute Dry Run | PASS | Camera event was received without an EDS mutation |
| Stop a designated EDS desktop | PASS | Alibaba console showed Stopped after a request from the pilot workflow |
| Camera-driven stop and unbind | PASS | Both Singapore pilot desktops were verified Stopped and unassigned. n8n execution 118 recorded success |
| Recover from a changed user assignment | PASS after repair | Execution 119 initially rejected a desktop because an earlier guard expected an exact set of users. Execution 120 retried the event after the guard was removed. The desktop shut down and its assigned user was removed. The other desktop was already stopped and unassigned |
| Telegram stage and outcome messages | PASS | Group reported the desktop outcome by display name and listed the users removed during the retry. Bot reported successful delivery to both configured direct recipients |
| Android MP4 export | PASS | Aqara Download wrote a camera MP4 to shared DCIM storage |
| Termux export detection | PASS | Operator reported `PASS. Aqara export detected.` after downloading a new clip |
| Real OSS upload | PASS | Operator reported OSS accepted the PUT and confirmed the object appeared in the private Frankfurt bucket |
| Direct IFTTT → Function Compute | Pending | The route was selected for production planning. End-to-end execution and timeout behavior remain to be tested |
| Download from notification with locked phone | Pending | Aqara exposed Download and Share and manual export worked |
| Automatic per-clip URL issuance and event correlation | Pending | The pilot used a manually issued URL and a manually downloaded clip |

## Failures investigated

- **Stop plus unbind affected the wrong kind of assignment in an early iteration.** Testing moved to the desktop-user entitlement API and verified the assigned-user list in the console.
- **A desktop with fewer users than the expected set was skipped.** The scope is now the two configured desktop IDs. Combined mode unbinds current assignments only after confirming the desktop is stopped. A partial outcome calls for manual follow-up.
- **Camera folder unavailable in Termux.** The same message covered both missing paths and permissions. Check `ls "$HOME/storage/dcim"` and the actual camera folder separately. Using a single `--folder="actual/path"` argument resolved the shell parsing issue.
- **Cloud Shell `aliyun` startup failed during extraction.** The built-in wrapper showed a gzip error and had no installed replacement binary. A verified gzip download of the official CLI run from a temporary directory succeeded. Version `3.6.8` listed the Frankfurt bucket and reported zero objects before the first upload.
- **Presigner could not find a CLI profile file.** The working Cloud Shell session supplied all three temporary values through `ALIBABA_CLOUD_ACCESS_KEY_ID`, `ALIBABA_CLOUD_ACCESS_KEY_SECRET`, and `ALIBABA_CLOUD_SECURITY_TOKEN`. The Python OSS SDK used these variables directly.
- **An initial upload URL was shared during troubleshooting.** A fresh short-lived URL for a different object key was used for the live upload test.

The account-specific deployment should be revalidated in Dry Run after migration. The source in this repository moves the lab-specific target IDs and Telegram setup selectors into deployment configuration.
