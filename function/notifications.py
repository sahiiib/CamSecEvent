"""Bounded outbox draining; independent of EDS success and EDS worker ownership."""
from psycopg.types.json import Jsonb
from telegram_alerts import TelegramAlerts

NOTIFICATION_LOCK = 724390120032
MAX_ATTEMPTS = 3


def run_once(store):
    with store.connect() as conn:
        if not conn.execute('SELECT pg_try_advisory_lock(%s) AS locked',
                            (NOTIFICATION_LOCK,)).fetchone()['locked']:
            return {'status': 'busy', 'sent': 0}
        with conn.transaction():
            # A send may have succeeded before its acknowledgement was persisted.
            # Record uncertainty, never automatically resend an abandoned sending row.
            conn.execute('''UPDATE notification_attempts SET finished_at=clock_timestamp(),
                result='{"status":"uncertain","reason":"sender_interrupted"}'
                WHERE finished_at IS NULL''')
            conn.execute('''UPDATE event_notifications SET status='uncertain',
                finished_at=clock_timestamp(), result='{"status":"uncertain","reason":"sender_interrupted"}'
                WHERE status='sending' ''')
        sent = 0
        for _ in range(3):
            with conn.transaction():
                row = conn.execute('''UPDATE event_notifications SET status='sending', attempts=attempts+1
                    WHERE notification_id=(SELECT notification_id FROM event_notifications
                        WHERE status='pending' AND next_attempt_at<=clock_timestamp()
                        ORDER BY next_attempt_at, notification_id LIMIT 1 FOR UPDATE SKIP LOCKED)
                    RETURNING *''').fetchone()
                if row is None:
                    break
                conn.execute('''INSERT INTO notification_attempts(notification_id, attempt_number)
                    VALUES (%s, %s)''', (row['notification_id'], row['attempts']))
            try:
                result = TelegramAlerts().deliver(row['chat_id'], row['message'])
            except Exception as error:
                result = {'status': 'uncertain', 'error_type': type(error).__name__}
            status = result['status']
            if status == 'retry':
                status = 'pending' if row['attempts'] < MAX_ATTEMPTS else 'failed'
            delay = result.get('retry_after', 30)
            with conn.transaction():
                conn.execute('''UPDATE notification_attempts SET finished_at=clock_timestamp(), result=%s
                    WHERE notification_id=%s AND attempt_number=%s''',
                    (Jsonb(result), row['notification_id'], row['attempts']))
                conn.execute('''UPDATE event_notifications SET status=%s, result=%s,
                    next_attempt_at=clock_timestamp() + %s * interval '1 second',
                    finished_at=CASE WHEN %s='pending' THEN NULL ELSE clock_timestamp() END
                    WHERE notification_id=%s AND status='sending' ''',
                    (status, Jsonb(result), delay, status, row['notification_id']))
            sent += int(status == 'accepted')
        return {'status': 'complete', 'sent': sent}
