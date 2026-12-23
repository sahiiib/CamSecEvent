"""PostgreSQL receipt + work queue: acceptance and dispatch are one durable write."""
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from eds_processing import confirmed
from reporting import destinations, render_report

# All events currently operate on one configured target set. Serialize workers.
WORKER_LOCK = 724390120031


class WorkExpired(RuntimeError):
    pass


class EventStore:
    def __init__(self, dsn):
        if not dsn:
            raise ValueError('EVENT_DATABASE_URL is required')
        self.dsn = dsn

    @classmethod
    def from_env(cls):
        return cls(os.environ.get('EVENT_DATABASE_URL', ''))

    def connect(self):
        return psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row,
                               connect_timeout=3,
                               options='-c statement_timeout=3000 -c lock_timeout=1000')

    def accept(self, payload, policy):
        source_id = payload.get('source_event_id') if payload.get('schema_version') == 2 else None
        with self.connect() as conn:
            with conn.transaction():
                row = conn.execute('''
                    INSERT INTO camera_events(event_id, payload, action_policy, source_event_id)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT ((payload->>'source'), (payload->>'camera'), source_event_id)
                    WHERE source_event_id IS NOT NULL AND duplicate_of IS NULL
                    DO NOTHING RETURNING event_id, received_at, deadline_at
                ''', (uuid4(), Jsonb(payload), Jsonb(policy), source_id)).fetchone()
                disposition = 'queued'
                if row is None:
                    # Unique index arbitration waits for the original transaction;
                    # this READ COMMITTED statement sees that committed original.
                    original = conn.execute('''SELECT event_id, payload FROM camera_events
                        WHERE payload->>'source'=%s AND payload->>'camera'=%s
                        AND source_event_id=%s AND duplicate_of IS NULL''',
                        (payload['source'], payload['camera'], source_id)).fetchone()
                    disposition = ('duplicate' if original['payload'] == payload
                                   else 'identity_conflict')
                    row = conn.execute('''INSERT INTO camera_events
                        (event_id, payload, action_policy, source_event_id, duplicate_of,
                         status, finished_at, outcome, report_pending)
                        VALUES (%s, %s, %s, %s, %s, %s, clock_timestamp(), %s, %s)
                        RETURNING event_id, received_at, deadline_at''',
                        (uuid4(), Jsonb(payload), Jsonb(policy), source_id, original['event_id'],
                         'duplicate' if disposition == 'duplicate' else 'needs_review',
                         Jsonb({'status': disposition}), disposition == 'identity_conflict')).fetchone()
                    canonical_id = original['event_id']
                else:
                    canonical_id = row['event_id']
            # Every delivery has its own durable receipt, even a conflicting retry.
            return dict(event_id=str(row['event_id']),
                        received_at=row['received_at'].isoformat(),
                        deadline_at=row['deadline_at'].isoformat(),
                        canonical_event_id=str(canonical_id), disposition=disposition)

    def claim(self, conn):
        """Caller holds the session lock. Never silently replay an interrupted action."""
        with conn.transaction():
            conn.execute('''UPDATE camera_events SET status='needs_review',
                finished_at=clock_timestamp(), outcome='{"status":"worker_interrupted"}', report_pending=true
                WHERE status='processing' ''')
            conn.execute('''UPDATE camera_events SET status='expired',
                finished_at=clock_timestamp(), outcome='{"status":"queue_deadline_exceeded"}', report_pending=true
                WHERE status='pending' AND deadline_at <= clock_timestamp() + interval '10 seconds' ''')
            self.finalize_followers(conn)
            self.queue_reports(conn)
            row = conn.execute('''UPDATE camera_events SET status='processing',
                attempt_id=%s, attempts=attempts+1, started_at=clock_timestamp()
                WHERE event_id=(SELECT event_id FROM camera_events WHERE status='pending'
                    ORDER BY deadline_at, received_at, event_id LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING *''', (uuid4(),)).fetchone()
            if row is not None and row['payload'].get('event_type') == 'unknown_face_detected':
                # Freeze at most 100 currently visible requests BEFORE any EDS work.
                # Arrivals during processing remain pending for a fresh state check.
                conn.execute('''UPDATE camera_events SET status='coalesced', coalesced_into=%s,
                    outcome='{"status":"shared_processing"}'
                    WHERE event_id IN (SELECT event_id FROM camera_events
                        WHERE status='pending' AND action_policy=%s
                        AND payload->>'source'=%s AND payload->>'camera'=%s
                        AND payload->>'event_type'='unknown_face_detected'
                        AND deadline_at >= %s
                        ORDER BY deadline_at, received_at, event_id
                        LIMIT 99 FOR UPDATE SKIP LOCKED)''',
                    (row['event_id'], Jsonb(row['action_policy']), row['payload']['source'],
                     row['payload']['camera'], row['deadline_at']))
            return row

    def finalize_followers(self, conn):
        # Run in the same transaction as terminal root transitions, including recovery.
        conn.execute('''UPDATE camera_events follower
            SET finished_at=root.finished_at,
                outcome=jsonb_build_object('status', 'shared_result', 'result_status', root.status)
            FROM camera_events root WHERE follower.coalesced_into=root.event_id
            AND follower.status='coalesced' AND follower.finished_at IS NULL
            AND root.status IN ('succeeded', 'dry_run', 'needs_review', 'expired')''')

    def guard(self, conn, row):
        owned = conn.execute('''SELECT 1 FROM camera_events WHERE event_id=%s
            AND attempt_id=%s AND status='processing'
            AND deadline_at > clock_timestamp() + interval '10 seconds' ''',
            (row['event_id'], row['attempt_id'])).fetchone()
        if not owned:
            raise WorkExpired('Work no longer actionable')

    def finish(self, conn, row, status, outcome):
        with conn.transaction():
            outcome = self.complete_outcome(conn, row, outcome)
            if status == 'succeeded' and (not outcome['verification_recorded'] or
                                          not confirmed(row['action_policy'], outcome)):
                raise ValueError('Success requires durable verified EDS observations')
            updated = conn.execute('''UPDATE camera_events SET status=%s, outcome=%s,
                finished_at=clock_timestamp(), report_pending=true WHERE event_id=%s AND attempt_id=%s
                AND status='processing' ''',
                (status, Jsonb(outcome), row['event_id'], row['attempt_id'])).rowcount
            if updated != 1:
                raise RuntimeError('Worker no longer owns event')
            self.finalize_followers(conn)
            self.queue_reports(conn, row['event_id'])

    def record_step(self, conn, row, kind, target, detail):
        inserted = conn.execute('''INSERT INTO event_steps(event_id, attempt_id, kind, target_id, detail)
            SELECT event_id, attempt_id, %s, %s, %s FROM camera_events
            WHERE event_id=%s AND attempt_id=%s AND status='processing' ''',
            (kind, target, Jsonb(detail), row['event_id'], row['attempt_id'])).rowcount
        if inserted != 1:
            raise RuntimeError('Cannot record evidence for an unowned attempt')

    def complete_outcome(self, conn, row, outcome):
        outcome = dict(outcome)
        observations, initial, actions = {}, {}, {}
        steps = conn.execute('''SELECT kind, target_id, detail FROM event_steps
            WHERE event_id=%s AND attempt_id=%s ORDER BY step_id''',
            (row['event_id'], row['attempt_id'])).fetchall()
        for step in steps:
            detail, target = step['detail'], step['target_id']
            if step['kind'] == 'observation':
                initial.setdefault(target, detail)
                observations[target] = detail
            elif step['kind'] in ('action_intent', 'action_result'):
                actions[(target, detail['kind'])] = detail
        outcome['observations'] = observations
        outcome['initial_observations'] = initial
        outcome['actions'] = list(actions.values())
        outcome['verification_recorded'] = bool(steps and steps[-1]['kind'] == 'verification_complete'
                                                and steps[-1]['detail'].get('verified') is True)
        outcome.setdefault('verified', False)
        outcome.update(event_id=str(row['event_id']), attempt_id=str(row['attempt_id']) if row['attempt_id'] else None,
                       policy=row['action_policy'], received_at=row['received_at'].isoformat(),
                       started_at=row['started_at'].isoformat() if row['started_at'] else None,
                       deadline_at=row['deadline_at'].isoformat(), evidence_steps=len(steps))
        if row['finished_at']:
            outcome.update(finished_at=row['finished_at'].isoformat(),
                           receipt_to_finish_seconds=(row['finished_at'] - row['received_at']).total_seconds(),
                           processing_seconds=(row['finished_at'] - row['started_at']).total_seconds()
                           if row['started_at'] else None)
        return outcome

    def queue_reports(self, conn, event_id=None):
        # Caller owns a transaction. Outcome and its report jobs become visible together.
        rows = conn.execute('''SELECT * FROM camera_events WHERE report_pending
            AND (%s::uuid IS NULL OR event_id=%s) ORDER BY received_at
            LIMIT 100 FOR UPDATE SKIP LOCKED''', (event_id, event_id)).fetchall()
        for row in rows:
            # Recovery also retains the last durable partial evidence.
            outcome = self.complete_outcome(conn, row, row['outcome'])
            row['outcome'] = outcome
            count = conn.execute('''SELECT count(*) AS n FROM camera_events
                WHERE event_id=%s OR coalesced_into=%s''', (row['event_id'], row['event_id'])).fetchone()['n']
            message = render_report(row, count)
            for label, address in destinations():
                conn.execute('''INSERT INTO event_notifications
                    (notification_id, event_id, recipient, chat_id, message)
                    VALUES (%s, %s, %s, %s, %s) ON CONFLICT(event_id, recipient) DO NOTHING''',
                    (uuid4(), row['event_id'], label, address, message))
            conn.execute('UPDATE camera_events SET report_pending=false, outcome=%s WHERE event_id=%s',
                         (Jsonb(outcome), row['event_id']))
