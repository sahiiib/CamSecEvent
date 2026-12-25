"""Archive-only contracts. Never translate event kinds into EDS commands."""
from datetime import datetime, timezone
import re

ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')
# Owner narrowed the archive scope to Face events; other kinds must not be uploaded.
KINDS = {'unknown_face', 'known_face'}
MAX_CLIP_BYTES = 256 * 1024 * 1024


def timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError('invalid_timestamp')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('timezone_required')
    return result.astimezone(timezone.utc)


def event_document(value):
    fields = {'schema_version', 'source_event_id', 'camera', 'event_type',
              'occurred_at', 'clock_uncertainty_seconds', 'clip_expected'}
    if isinstance(value,dict) and value.get('schema_version')==2:
        fields=fields|{'source_binding'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError('invalid_archive_fields')
    if type(value['schema_version']) is not int or value['schema_version'] not in (1,2):
        raise ValueError('invalid_archive_version')
    if not isinstance(value['source_event_id'], str) or not ID.fullmatch(value['source_event_id']):
        raise ValueError('invalid_source_identity')
    if value['camera'] != 'Gogol' or value['event_type'] not in KINDS:
        raise ValueError('invalid_archive_source')
    if type(value['clip_expected']) is not bool:
        raise ValueError('invalid_clip_expectation')
    uncertainty = value['clock_uncertainty_seconds']
    if uncertainty is not None and (type(uncertainty) is not int or not 0 <= uncertainty <= 86400):
        raise ValueError('invalid_clock_uncertainty')
    if value['occurred_at'] is not None:
        timestamp(value['occurred_at'])
    if value['schema_version']==2:
        binding,kind=ui_binding(value['source_binding'],value['camera'])
        if (value['source_event_id']!=aqara_identity(value['camera'],binding['source_filename'])
                or kind!=value['event_type'] or value['occurred_at'] is not None
                or value['clock_uncertainty_seconds'] is not None or not value['clip_expected']):
            raise ValueError('ui_event_binding_mismatch')
    return dict(value)


def clip_document(value, event):
    fields = {'source_event_id', 'camera', 'started_at', 'ended_at', 'sha256', 'size', 'identity_basis'}
    ui=event.get('schema_version')==2
    if ui: fields=fields|{'duration_seconds','source_binding_sha256'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError('invalid_clip_fields')
    if (value['source_event_id'] != event['source_event_id'] or value['camera'] != event['camera']
            or value['identity_basis'] != ('aqara_ui_binding' if ui else 'source_event_id')):
        raise ValueError('clip_identity_mismatch')
    if not isinstance(value['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', value['sha256']):
        raise ValueError('invalid_clip_digest')
    if type(value['size']) is not int or not 0 < value['size'] <= MAX_CLIP_BYTES:
        raise ValueError('invalid_clip_size')
    if ui:
        import math
        event_document(event)
        duration=value['duration_seconds']
        if (type(duration) not in (int,float) or not math.isfinite(duration) or not 0<duration<=180
                or value['started_at'] is not None or value['ended_at'] is not None
                or value['source_binding_sha256']!=binding_digest(event['source_binding'])):
            raise ValueError('invalid_ui_clip_evidence')
        return dict(value)
    start, end = timestamp(value['started_at']), timestamp(value['ended_at'])
    if not 0 < (end-start).total_seconds() <= 180:
        raise ValueError('invalid_clip_duration')
    if event['occurred_at'] is None or event['clock_uncertainty_seconds'] is None:
        raise ValueError('unverified_event_clock')
    from datetime import timedelta
    occurred = timestamp(event['occurred_at'])
    uncertainty = timedelta(seconds=event['clock_uncertainty_seconds'])
    # Require the complete uncertainty interval inside the clip, never nearest-time matching.
    if not start <= occurred-uncertainty <= occurred+uncertainty <= end:
        raise ValueError('clip_time_mismatch')
    if not event['clip_expected']:
        raise ValueError('unexpected_clip')
    return dict(value)

# V2 binds an export through a verified UI sequence. It does not invent UTC or
# clip wall-clock bounds from download time, filename digits or container tags.
def binding_digest(binding):
    import hashlib, json
    return hashlib.sha256(json.dumps(binding,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def aqara_identity(camera, filename):
    import hashlib, json
    return 'aqara-ui:'+hashlib.sha256(json.dumps([camera,filename],separators=(',',':')).encode()).hexdigest()


def ui_binding(value, camera):
    fields={'method','source_filename','displayed_at','list_title','playback_title','room','ui_profile'}
    if not isinstance(value,dict) or set(value)!=fields:
        raise ValueError('invalid_ui_binding')
    if value['method']!='aqara_share_filename_v1' or value['ui_profile']!='aqara-6.4.8-720x1640':
        raise ValueError('unreviewed_ui_binding')
    if not isinstance(value['source_filename'],str) or not re.fullmatch(r'camera_[0-9]{10,20}\.mp4',value['source_filename']):
        raise ValueError('invalid_ui_filename')
    for field in ('list_title','playback_title','room'):
        text=value[field]
        if not isinstance(text,str) or not 1<=len(text)<=256 or any(ord(c)<32 for c in text):
            raise ValueError('invalid_ui_label')
    if not isinstance(value['displayed_at'],str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}',value['displayed_at']):
        raise ValueError('invalid_local_event_time')
    datetime.fromisoformat(value['displayed_at'])
    title=value['playback_title']
    if re.fullmatch(r'Unknown person(?: and .+)? detected',title): kind='unknown_face'
    elif (title.endswith(' detected') and len(title)>9 and title[:-9] not in
          {'Person','Motion','Package','Animal','Vehicle','Fire','Dog','Cat'}): kind='known_face'
    else: raise ValueError('unclassified_face_title')
    return dict(value),kind


def ui_event_document(binding,camera='Gogol'):
    binding,kind=ui_binding(binding,camera)
    return event_document(dict(schema_version=2,source_event_id=aqara_identity(camera,binding['source_filename']),
        camera=camera,event_type=kind,occurred_at=None,clock_uncertainty_seconds=None,
        clip_expected=True,source_binding=binding))
