"""Private, read-only operational probe. No EDS, Telegram or mutation dispatch."""
import json
from event_contract import unique_object
from event_store import EventStore
from target_policy import validate, InvalidPolicy


def assess(metrics):
    alerts=[]
    def add(code,severity): alerts.append({'code':code,'severity':severity})
    age=metrics['oldest_pending_seconds']
    if age is not None and age >= 30:
        add('event_queue_age', 'critical' if age >= 120 else 'warning')
    if metrics['pending_events'] >= 100:
        add('event_queue_depth','critical')
    if metrics['oldest_processing_seconds'] is not None and metrics['oldest_processing_seconds'] >= 150:
        add('worker_stuck','critical')
    if metrics['heartbeat_age_seconds'] is None or metrics['heartbeat_age_seconds'] >= 180:
        add('worker_heartbeat_missing','critical')
    if metrics['recent_review_events']:
        add('events_need_review','critical')
    if metrics['notification_problems']:
        add('notification_delivery_problem','critical')
    if metrics['oldest_notification_seconds'] is not None and metrics['oldest_notification_seconds'] >= 60:
        add('notification_backlog','warning')
    if not metrics['policy_valid']:
        add('target_policy_invalid','critical')
    return {'status':'critical' if any(a['severity']=='critical' for a in alerts) else
                    'warning' if alerts else 'ok', 'alerts':alerts, 'metrics':metrics}


def read_metrics(conn):
    # Caller must use read-only transaction. Aggregate only; no IDs, payloads or chat addresses.
    metrics=conn.execute("""SELECT clock_timestamp() AS sampled_at,
        (SELECT count(*) FROM camera_events WHERE status='pending') AS pending_events,
        (SELECT extract(epoch FROM (clock_timestamp()-min(received_at)))::float
         FROM camera_events WHERE status='pending') AS oldest_pending_seconds,
        (SELECT extract(epoch FROM (clock_timestamp()-min(started_at)))::float
         FROM camera_events WHERE status='processing') AS oldest_processing_seconds,
        (SELECT count(*) FROM camera_events WHERE status IN ('needs_review','expired')
         AND finished_at >= clock_timestamp()-interval '15 minutes') AS recent_review_events,
        (SELECT extract(epoch FROM (clock_timestamp()-max(last_seen)))::float
         FROM worker_heartbeat) AS heartbeat_age_seconds,
        (SELECT count(*) FROM event_notifications WHERE status IN ('failed','uncertain','not_configured')
         AND finished_at >= clock_timestamp()-interval '15 minutes') AS notification_problems,
        (SELECT extract(epoch FROM (clock_timestamp()-min(next_attempt_at)))::float
         FROM event_notifications WHERE status='pending' AND next_attempt_at<=clock_timestamp()) AS oldest_notification_seconds
        """).fetchone()
    row=conn.execute('''SELECT p.document FROM public.target_policy_active a
        JOIN public.target_policy_revisions p ON p.revision=a.revision WHERE a.singleton''').fetchone()
    try:
        validate(row['document'] if row else None)
        metrics['policy_valid']=True
    except InvalidPolicy:
        metrics['policy_valid']=False
    metrics['sampled_at']=metrics['sampled_at'].isoformat()
    return metrics


def handler(event, context):
    # Deploy only as a private invoke target with a separate read-only monitor DSN.
    if isinstance(event, (str,bytes)):
        if len(event)>2048:
            raise ValueError('Private operations check required')
        event=json.loads(event, object_pairs_hook=unique_object)
    if event != {'kind':'operations_check'}:
        raise ValueError('Private operations check required')
    try:
        with EventStore.from_env().connect() as conn, conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            return assess(read_metrics(conn))
    except Exception:
        # Do not echo DB exceptions/DSNs and do not report an outage as healthy.
        return {'status':'critical','alerts':[{'code':'operations_probe_failed','severity':'critical'}]}
