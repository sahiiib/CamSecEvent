# Operations and handover

## Camera operator

1. Open the Gogol camera in Aqara Home under the authorized operator account.
2. Use the camera's face management section to enroll or remove authorized faces. Check the updated entry in the app after saving. Review the labels against the current authorized-user list.
3. Confirm the automation's signal is **Unknown face detected**.
4. Arrange a controlled test with the IT owner. Record the event time, expected classification, actual alert, and action outcome. Exercise a familiar face and movement without a face before enabling live EDS actions in a new deployment.

## IT response

1. Read the bot outcome in the private operations group and record the incident time.
2. Verify the desktop name, region, power state, and user assignments in the EDS console. A stop request accepted by the API is distinct from a confirmed Stopped state.
3. If a result is partial or unconfirmed, check the caption and Function Compute logs. Confirm authorization before making further manual changes to assignments. Telegram indicates if direct delivery failed.
4. For video review, use the original event in Aqara or the approved private OSS account. Match the clip to the event by evidence available in the camera timeline. The one-shot uploader does not establish that match automatically.
5. Disable the Stop action flag to put an installation back into Dry Run. Keep the upload archive private and handle viewing access through the account's approved roles.

## Acceptance after moving accounts

- Verify repository access and identify the accounts that own Aqara Home, IFTTT, Function Compute, OSS, and the Telegram bot.
- Load current settings and secrets from the authorized owners. Deploy with EDS actions disabled and explicitly configure the two approved test targets.
- Validate that an unknown face reaches the direct IFTTT endpoint. Record negative-control outcomes for a known face and motion without a face.
- Check IFTTT's behavior if the HTTP call lasts as long as the combined stop/unbind operation. A timeout does not establish that EDS changes stopped. Review Function Compute and EDS before retrying.
- Repeat the Stop-only test, then the combined test on two designated pilot desktops. Verify final power and assignment state in EDS.
- Repeat one Android-to-OSS upload into a unique object key. Track automatically obtaining the matching event clip and a fresh upload URL as separate next milestones.
