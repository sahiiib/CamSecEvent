"""Durable archive catalog, separate from action dispatch. No EDS imports or calls."""
from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
from archive_contract import event_document, clip_document, ID
import os
import psycopg
from psycopg.rows import dict_row


class ArchiveStore:
    def __init__(self, dsn):
        if not dsn:
            raise ValueError('ARCHIVE_DATABASE_URL required')
        self.dsn = dsn

    @classmethod
    def from_env(cls):
        return cls(os.environ.get('ARCHIVE_DATABASE_URL', ''))

    def connect(self):
        return psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row,
            connect_timeout=3, options='-c statement_timeout=3000 -c lock_timeout=1000')

    def receive(self, device_id, document):
        document = event_document(document)
        if not isinstance(device_id, str) or not ID.fullmatch(device_id) or device_id == 'security-projector':
            raise ValueError('invalid_device')
        with self.connect() as conn, conn.transaction():
            row = conn.execute('''INSERT INTO archive_events
                (archive_id,device_id,source_event_id,document,status) VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT(device_id,source_event_id) DO NOTHING RETURNING *''',
                (uuid4(),device_id,document['source_event_id'],Jsonb(document),
                 'waiting_clip' if document['clip_expected'] else 'metadata_only')).fetchone()
            disposition = 'accepted'
            if row is None:
                row = conn.execute('''SELECT * FROM archive_events WHERE device_id=%s AND source_event_id=%s
                    FOR UPDATE''',(device_id,document['source_event_id'])).fetchone()
                disposition = 'duplicate' if row['document'] == document else 'identity_conflict'
                if disposition == 'identity_conflict':
                    conn.execute("UPDATE archive_events SET status='needs_review' WHERE archive_id=%s",(row['archive_id'],))
            conn.execute('''INSERT INTO archive_receipts(receipt_id,archive_id,document,disposition)
                VALUES (%s,%s,%s,%s)''',(uuid4(),row['archive_id'],Jsonb(document),disposition))
            return {'archive_id':str(row['archive_id']), 'disposition':disposition}

    def prepare(self, device_id, archive_id, clip):
        archive_id = UUID(archive_id)
        with self.connect() as conn, conn.transaction():
            row = conn.execute('SELECT * FROM archive_events WHERE archive_id=%s AND device_id=%s FOR UPDATE',
                               (archive_id,device_id)).fetchone()
            if not row or row['status'] in ('needs_review','metadata_only'):
                raise ValueError('archive_not_uploadable')
            clip = clip_document(clip,row['document'])
            if row['clip'] is not None and row['clip'] != clip:
                raise ValueError('clip_conflict')
            key = f'archive/v1/{archive_id}/{clip["sha256"]}.mp4'
            conn.execute('''UPDATE archive_events SET clip=%s, object_key=%s,
                status=CASE WHEN status='archived' THEN status ELSE 'upload_pending' END
                WHERE archive_id=%s''',(Jsonb(clip),key,archive_id))
            return {'archive_id':str(archive_id),'object_key':key,'clip':clip,'status':row['status']}

    def complete(self, device_id, archive_id, verified):
        """Only a trusted object verifier supplies verified; never a client HTTP body."""
        with self.connect() as conn, conn.transaction():
            row = conn.execute('SELECT * FROM archive_events WHERE archive_id=%s AND device_id=%s FOR UPDATE',
                               (UUID(archive_id),device_id)).fetchone()
            if not row or not row['clip'] or row['status'] not in ('upload_pending','archived'):
                raise ValueError('archive_not_uploadable')
            if verified != {'object_key':row['object_key'],'sha256':row['clip']['sha256'],
                            'size':row['clip']['size'], 'private':True}:
                raise ValueError('object_not_verified')
            conn.execute('''UPDATE archive_events SET status='archived',
                archived_at=coalesce(archived_at,clock_timestamp()),
                retain_until=coalesce(retain_until,clock_timestamp()+interval '90 days')
                WHERE archive_id=%s''',(row['archive_id'],))
            return {'status':'archived','archive_id':str(row['archive_id'])}

    def maintenance(self):
        with self.connect() as conn, conn.transaction():
            conn.execute("""UPDATE archive_events SET status='missing_clip'
                WHERE status='waiting_clip' AND received_at < clock_timestamp()-interval '10 minutes'""")
            return conn.execute("""SELECT status,count(*) AS count FROM archive_events GROUP BY status""").fetchall()

    def retention_preview(self):
        # No deletion implementation: retention enablement is a separate reviewed action.
        with self.connect() as conn, conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            return conn.execute("""SELECT archive_id,object_key,retain_until FROM archive_events
                WHERE archived_at IS NOT NULL AND retain_until<=clock_timestamp()
                ORDER BY retain_until LIMIT 1000""").fetchall()

    def project_security_receipts(self):
        """Asynchronous, retry-safe copy. No critical-path dependency or guessed video link."""
        with self.connect() as conn, conn.transaction():
            rows = conn.execute('''SELECT event_id,payload FROM camera_events c
                WHERE NOT EXISTS(SELECT 1 FROM archive_events a WHERE a.security_event_id=c.event_id)
                ORDER BY received_at LIMIT 100''').fetchall()
            count = 0
            for row in rows:
                inserted = conn.execute('''INSERT INTO archive_events
                    (archive_id,device_id,source_event_id,document,status,security_event_id)
                    VALUES (%s,'security-projector',%s,%s,'needs_review',%s)
                    ON CONFLICT DO NOTHING RETURNING archive_id''',
                    (uuid4(),str(row['event_id']),Jsonb(row['payload']),row['event_id'])).fetchone()
                if inserted:
                    conn.execute('''INSERT INTO archive_receipts(receipt_id,archive_id,document,disposition)
                        VALUES (%s,%s,%s,'security_projection')''',
                        (uuid4(),inserted['archive_id'],Jsonb(row['payload'])))
                    count += 1
            return count
