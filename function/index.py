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
from target_policy import snapshot
from execution_budget import ExecutionBudget, BoundedEDS
from ingress_security import authenticate, IngressRejected, MAX_BODY_BYTES

LOGGER = logging.getLogger(__name__)


def response(status_code, status, **fields):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps({"status": status, **fields}),
    }


def handler(event, context):
    if isinstance(event, (str, bytes)) and len(event) > MAX_BODY_BYTES * 3:
        return response(413, "request_too_large")
    try:
        request = event if isinstance(event, dict) else json.loads(event, object_pairs_hook=unique_object)
        if request["requestContext"]["http"]["method"] != "POST":
            return response(405, "post_required")
        authenticate(request)
        body = request["body"]
        if not isinstance(body, (str, bytes)):
            return response(400, "invalid_request")
        if len(body) > MAX_BODY_BYTES * 2:
            return response(413, "request_too_large")
        if request.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True)
        if len(body.encode("utf-8") if isinstance(body, str) else body) > MAX_BODY_BYTES:
            return response(413, "request_too_large")
        payload = json.loads(body, object_pairs_hook=unique_object)
    except IngressRejected as error:
        return response(error.code, error.reason)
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
        receipt = EventStore.from_env().accept(payload)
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
    """Read-only helper; acceptance resolves its snapshot within its transaction."""
    with EventStore.from_env().connect() as conn:
        return snapshot(conn)


def process_event(camera_event, context, guard=lambda: None, audit=lambda *args: None,
                  *, policy, mutation_scope, budget=None):
    """Use only the queued snapshot; worker fences it against the active revision."""
    guard()
    audit('processing_started', None, {'policy': policy})
    if policy['unbind']:
        # Assignment ordering is a separate acceptance gate. Never execute the
        # old Stop-then-Unbind flow or implicitly Stop an Unbind-only policy.
        return response(409, 'unbind_not_ready', verified=False)
    if not policy['stop']:
        metadata = {'event': camera_event} if camera_event is not None else {}
        return response(200, 'dry_run', verified=False, region=policy['region'],
                        targets=policy['targets'], revision=policy['revision'], **metadata)
    budget = budget or ExecutionBudget(180)
    budget.check(5)
    credentials = context.credentials
    config = Config(access_key_id=credentials.access_key_id,
                    access_key_secret=credentials.access_key_secret,
                    security_token=credentials.security_token,
                    endpoint='ecd.' + policy['region'] + '.aliyuncs.com',
                    connect_timeout=3000, read_timeout=5000)
    result = reconcile(BoundedEDS(EcdClient(config), budget), policy['targets'], guard, audit,
                       region=policy['region'], mutation_scope=mutation_scope, budget=budget)
    return response(200 if result['verified'] else 409, **result)
