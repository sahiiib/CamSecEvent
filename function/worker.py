"""Private FC async/timer entry point. Never attach a public HTTP trigger."""
import json
import logging

import index
from event_contract import validate_camera_event
from event_store import EventStore, WORKER_LOCK, WorkExpired
from dispatch import wake_worker
from eds_processing import confirmed
from notifications import run_once as notify_once

LOGGER = logging.getLogger(__name__)


def run_once(store, context):
    # Session lock survives commits and is released on close/crash. Keep this
    # connection open throughout EDS processing; never reconnect behind its back.
    with store.connect() as conn:
        if not conn.execute('SELECT pg_try_advisory_lock(%s) AS locked',
                            (WORKER_LOCK,)).fetchone()['locked']:
            return {'status': 'busy'}
        row = store.claim(conn)
        if row is None:
            return {'status': 'idle'}
        try:
            if row['action_policy'] != index.action_policy():
                status, outcome = 'needs_review', {'status': 'action_policy_changed'}
            else:
                payload = row['payload']
                event = (None if payload == {'action': 'stop-test-desktop', 'source': 'gogol'}
                         else validate_camera_event(payload))
                result = index.process_event(event, context, lambda: store.guard(conn, row),
                    lambda kind, target, detail: store.record_step(conn, row, kind, target, detail))
                outcome = json.loads(result['body'])
                status = ('succeeded' if confirmed(row['action_policy'], outcome) else
                          'dry_run' if not row['action_policy']['stop'] and outcome['status'] == 'dry_run'
                          else 'needs_review')
        except WorkExpired:
            status, outcome = 'needs_review', {'status': 'processing_deadline_exceeded'}
        except Exception as error:
            LOGGER.error('Worker failed event_id=%s error_type=%s',
                         row['event_id'], type(error).__name__)
            status, outcome = 'needs_review', {'status': 'processing_failed'}
        # If DB write fails, propagate failure. Next invocation marks this record
        # interrupted, never success; EDS effects may already have occurred.
        store.finish(conn, row, status, outcome)
        return {'event_id': str(row['event_id']), 'status': status}


def handler(event, context):
    # This is defense in depth, NOT authentication. Restrict FC InvokeFunction via
    # RAM; allow only the intake/self invocation roles and recovery timer.
    # Ignore timer payload entirely: requests cannot choose work or targets.
    if isinstance(event, (str, bytes)):
        event = json.loads(event)
    if (not isinstance(event, dict) or 'requestContext' in event or
            (event != {'kind': 'drain'} and 'triggerTime' not in event)):
        raise ValueError('Private worker invocation required')
    result = run_once(EventStore.from_env(), context)
    if 'event_id' in result:
        # Lock is already released. Drain backlog promptly; timer recovers a lost wake.
        try:
            if not wake_worker(context):
                LOGGER.warning('Next worker wake deferred')
        except Exception as error:
            LOGGER.warning('Next worker wake failed error_type=%s', type(error).__name__)
    try:
        notify_once(EventStore.from_env())
    except Exception as error:
        # Never rerun EDS because Telegram or its result persistence failed.
        LOGGER.error('Notification drain failed error_type=%s', type(error).__name__)
    return result
