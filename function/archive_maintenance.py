"""Private archive recovery tick, no EDS/OSS calls or object deletion."""
import json
from archive_store import ArchiveStore


def handler(event, context):
    if isinstance(event,(str,bytes)):
        event=json.loads(event)
    if event!={'kind':'archive_maintenance'}:
        raise ValueError('private_archive_maintenance_required')
    store=ArchiveStore.from_env()
    projected=store.project_security_receipts()
    counts=store.maintenance()
    return {'projected':projected,'counts':counts,
            'review_required':any(row['status'] in ('needs_review','missing_clip') and row['count'] for row in counts)}
