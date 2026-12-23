"""Accept a Gogol webhook and stop the designated Singapore test desktop."""

import base64
import json
import logging
import os
import time

from alibabacloud_ecd20200930.client import Client as EcdClient
from alibabacloud_ecd20200930.models import (
    DescribeDesktopsRequest,
    ModifyEntitlementRequest,
    StopDesktopsRequest,
)
from alibabacloud_tea_openapi.models import Config

from telegram_alerts import TelegramAlerts

REGION = "ap-southeast-1"
DESKTOP_ID = os.getenv("EDS_PRIMARY_DESKTOP_ID", "").strip()
SECONDARY_DESKTOP_ID = os.getenv("EDS_SECONDARY_DESKTOP_ID", "").strip()
ENDPOINT = "ecd.ap-southeast-1.aliyuncs.com"
LOGGER = logging.getLogger(__name__)


def response(status_code, status, **fields):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps({"status": status, **fields}),
    }


def handler(event, context):
    try:
        request = event if isinstance(event, dict) else json.loads(event)
        if request["requestContext"]["http"]["method"] != "POST":
            return response(405, "post_required")
        body = request["body"]
        if request.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True)
        payload = json.loads(body)
    except (KeyError, TypeError, ValueError, AttributeError):
        return response(400, "invalid_request")

    alerts = TelegramAlerts()
    if payload == {"action": "telegram-setup", "source": "gogol"}:
        if os.getenv("GOGOL_TELEGRAM_SETUP_ENABLED") != "true":
            return response(403, "setup_disabled")
        ids = alerts.discover()
        if ids is None:
            return response(502, "telegram_setup_unavailable")
        return response(200, "telegram_destinations", **ids)

    if payload == {"action": "telegram-test", "source": "gogol"}:
        if os.getenv("GOGOL_TELEGRAM_SETUP_ENABLED") != "true":
            return response(403, "setup_disabled")
        note = "🧪 Gogol | Security notification delivery test. No action was taken on any desktop."
        group_ok = alerts.group(note)
        private = {
            name: alerts.send(address, note)
            for name, address in alerts.recipients.items()
        }
        return response(200, "telegram_test", group=group_ok, private=private)

    if payload != {"action": "stop-test-desktop", "source": "gogol"}:
        return response(400, "unexpected_payload")

    alerts.group("🚨 Gogol | Unknown-face alert received.")
    if os.getenv("EDS_STOP_ENABLED") != "true":
        alerts.group("🧪 Dry Run | No desktop was stopped or unassigned.")
        LOGGER.info("Gogol dry run, region=%s desktop=%s", REGION, DESKTOP_ID)
        return response(200, "dry_run", region=REGION, desktop_id=DESKTOP_ID)

    if not DESKTOP_ID or (os.getenv("EDS_UNBIND_ENABLED") == "true" and
                          (not SECONDARY_DESKTOP_ID or SECONDARY_DESKTOP_ID == DESKTOP_ID)):
        alerts.finish("❌ Gogol | Invalid target desktop configuration.", manual=True)
        return response(503, "invalid_target_configuration")

    try:
        credentials = context.credentials
        config = Config(
            access_key_id=credentials.access_key_id,
            access_key_secret=credentials.access_key_secret,
            security_token=credentials.security_token,
            endpoint=ENDPOINT,
            connect_timeout=3000,
            read_timeout=5000,
        )
        client = EcdClient(config)
        if os.getenv("EDS_UNBIND_ENABLED") == "true":
            return stop_and_unbind(client, alerts)
        alerts.group("⏳ Gogol | Requesting desktop shutdown.")
        result = client.stop_desktops(
            StopDesktopsRequest(region_id=REGION, desktop_id=[DESKTOP_ID])
        )
    except Exception as error:
        LOGGER.error("EDS action failed, error_type=%s", type(error).__name__)
        alerts.finish("❌ Gogol | Desktop operation failed.", manual=True)
        return response(502, "stop_request_failed")

    LOGGER.info("StopDesktops accepted, request_id=%s", result.body.request_id)
    alerts.finish("⏳ Gogol | Alibaba accepted the shutdown request. The desktop has not yet been confirmed stopped.")
    return response(202, "stop_requested", request_id=result.body.request_id)


def stop_and_unbind(client, alerts):
    targets = (DESKTOP_ID, SECONDARY_DESKTOP_ID)
    names = {desktop_id: f"Test desktop {number}" for number, desktop_id in enumerate(targets, 1)}
    results = {}
    stop_called = set()
    unbind_called = set()
    requested_users = {}
    confirmed_removed = {}
    observed_work = False
    deadline = time.monotonic() + 90
    while len(results) < len(targets):
        remaining = [desktop_id for desktop_id in targets if desktop_id not in results]
        desktop_list = client.describe_desktops(
            DescribeDesktopsRequest(region_id=REGION, desktop_id=remaining)
        ).body.desktops or []
        desktops = {desktop.desktop_id: desktop for desktop in desktop_list}
        for desktop_id in remaining:
            desktop = desktops.get(desktop_id)
            if desktop is None:
                results[desktop_id] = "desktop_not_verified"
                continue
            name = " ".join((getattr(desktop, "desktop_name", None) or "").split())
            if name:
                names[desktop_id] = name
            users = set(desktop.end_user_ids or [])
            state = desktop.desktop_status
            assigning = "ASSIGNING" in (getattr(desktop, "management_flags", None) or [])
            if desktop_id in requested_users and not assigning:
                confirmed_removed[desktop_id] = sorted(requested_users[desktop_id] - users)
            if state == "Stopped" and not users and not assigning:
                results[desktop_id] = "stopped_and_unbound"
                continue
            if state == "Running" and desktop_id not in stop_called:
                stop_called.add(desktop_id)
                try:
                    client.stop_desktops(
                        StopDesktopsRequest(region_id=REGION, desktop_id=[desktop_id])
                    )
                    observed_work = True
                    alerts.group(f"⏳ Gogol | Shutdown started: {names[desktop_id]}.")
                except Exception as error:
                    # Recheck state on the next poll if another webhook submitted the stop.
                    LOGGER.warning("Stop request returned %s", type(error).__name__)
            if state == "Stopped" and users and not assigning and desktop_id not in unbind_called:
                unbind_called.add(desktop_id)
                try:
                    client.modify_entitlement(
                        ModifyEntitlementRequest(region_id=REGION, desktop_id=desktop_id)
                    )
                    requested_users[desktop_id] = users
                    observed_work = True
                    alerts.group(f"⏳ Gogol | Removing user assignments: {names[desktop_id]}.")
                except Exception as error:
                    # A simultaneous invocation may already have submitted it.
                    LOGGER.warning("Unbind request returned %s", type(error).__name__)

        if len(results) == len(targets) or time.monotonic() >= deadline:
            for desktop_id in remaining:
                if desktop_id in results:
                    continue
                desktop = desktops[desktop_id]
                results[desktop_id] = (
                    "unbind_unconfirmed" if desktop.desktop_status == "Stopped"
                    else "stop_unconfirmed_" + str(desktop.desktop_status or "unknown")
                )
            break
        time.sleep(min(4, max(0, deadline - time.monotonic())))

    ok = all(status == "stopped_and_unbound" for status in results.values())
    if observed_work or not ok:
        label = "✅ Gogol | Shutdown and user removal confirmed." if ok else "⚠️ Gogol | The full result could not be confirmed."
        messages = {
            "stopped_and_unbound": "Stopped. No user assignments remain.",
            "desktop_not_verified": "Desktop could not be verified. No action taken.",
            "unbind_unconfirmed": "Stopped. User removal could not be confirmed.",
        }
        lines = []
        for desktop_id, status in results.items():
            if status.startswith("stop_unconfirmed_"):
                state = status.removeprefix("stop_unconfirmed_")
                detail = f"Shutdown not confirmed (Alibaba status: {state})."
            else:
                detail = messages[status]
            removed = confirmed_removed.get(desktop_id, [])
            users_text = ", ".join(removed) if removed else "None confirmed in this run"
            lines.append(f"{names[desktop_id]}: {detail} Users unbound: {users_text}.")
        alerts.finish("\n".join([label, *lines]), manual=not ok)
    return response(200 if ok else 409, "stopped_and_unbound" if ok else "incomplete",
                    results=results)
