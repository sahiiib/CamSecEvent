"""Persist Gogol webhooks; expose EDS processing only to the private worker."""

import base64
import json
import logging
import os

from alibabacloud_ecd20200930.client import Client as EcdClient
from alibabacloud_tea_openapi.models import Config

from telegram_alerts import TelegramAlerts
from event_contract import unique_object, validate_camera_event
from event_store import EventStore
from dispatch import wake_worker
from eds_processing import reconcile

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
        request = event if isinstance(event, dict) else json.loads(event, object_pairs_hook=unique_object)
        if request["requestContext"]["http"]["method"] != "POST":
            return response(405, "post_required")
        body = request["body"]
        if request.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True)
        payload = json.loads(body, object_pairs_hook=unique_object)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return response(400, "invalid_request")

    if payload == {"action": "telegram-setup", "source": "gogol"}:
        if os.getenv("GOGOL_TELEGRAM_SETUP_ENABLED") != "true":
            return response(403, "setup_disabled")
        ids = TelegramAlerts().discover()
        if ids is None:
            return response(502, "telegram_setup_unavailable")
        return response(200, "telegram_destinations", **ids)

    if payload == {"action": "telegram-test", "source": "gogol"}:
        if os.getenv("GOGOL_TELEGRAM_SETUP_ENABLED") != "true":
            return response(403, "setup_disabled")
        alerts = TelegramAlerts()
        note = "🧪 Gogol | Security notification delivery test. No action was taken on any desktop."
        group_ok = alerts.group(note)
        private = {
            name: alerts.send(address, note)
            for name, address in alerts.recipients.items()
        }
        return response(200, "telegram_test", group=group_ok, private=private)

    if payload != {"action": "stop-test-desktop", "source": "gogol"}:
        try:
            validate_camera_event(payload)
        except ValueError as error:
            return response(400, "invalid_event", reason=str(error))

    try:
        receipt = EventStore.from_env().accept(payload, action_policy())
    except Exception as error:
        LOGGER.error("Event persistence failed, error_type=%s", type(error).__name__)
        return response(503, "event_store_unavailable")
    if receipt.get('disposition') == 'identity_conflict':
        return response(409, 'event_identity_conflict', **receipt)
    try:
        if not wake_worker(context):
            LOGGER.warning("Worker wake deferred event_id=%s", receipt['event_id'])
    except Exception as error:
        LOGGER.warning("Worker wake failed event_id=%s error_type=%s",
                       receipt['event_id'], type(error).__name__)
    return response(202, "accepted", **receipt)


def action_policy():
    """Bind queued work to the reviewed targets and action flags, never credentials."""
    return dict(primary=DESKTOP_ID, secondary=SECONDARY_DESKTOP_ID,
                stop=os.getenv("EDS_STOP_ENABLED") == "true",
                unbind=os.getenv("EDS_UNBIND_ENABLED") == "true")


def process_event(camera_event, context, guard=lambda: None, audit=lambda *args: None):
    """EDS-only execution; final reporting happens after the result is committed."""
    guard()
    policy = action_policy()
    audit('processing_started', None, {'policy': policy})
    if not policy['stop']:
        metadata = {'event': camera_event} if camera_event is not None else {}
        return response(200, 'dry_run', verified=False, region=REGION,
                        desktop_id=DESKTOP_ID, **metadata)
    if not DESKTOP_ID or (policy['unbind'] and
                          (not SECONDARY_DESKTOP_ID or SECONDARY_DESKTOP_ID == DESKTOP_ID)):
        return response(503, 'invalid_target_configuration', verified=False)
    credentials = context.credentials
    config = Config(access_key_id=credentials.access_key_id,
                    access_key_secret=credentials.access_key_secret,
                    security_token=credentials.security_token,
                    endpoint=ENDPOINT, connect_timeout=3000, read_timeout=5000)
    targets = [DESKTOP_ID, SECONDARY_DESKTOP_ID] if policy['unbind'] else [DESKTOP_ID]
    result = reconcile(EcdClient(config), targets, policy['unbind'], guard, audit)
    return response(200 if result['verified'] else 409, **result)
