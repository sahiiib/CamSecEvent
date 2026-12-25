"""Attest the rendered Aqara day-list boundary, not a cloud database total."""
from dataclasses import asdict
import hashlib
import json
from aqara_device import DeviceUnavailable,PACKAGE
from aqara_navigation import parsed
from aqara_ui import read_list


def identity(row):
    return row.displayed_time,row.room,row.camera,row.title


def source_digest(rows):
    return hashlib.sha256(json.dumps([identity(r) for r in rows],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def native_boundary(raw,visible,camera):
    root=parsed(raw)
    containers=[n for n in root.iter('node') if n.get('package')==PACKAGE
        and n.get('class')=='android.view.View' and n.get('bounds')=='[32,460][688,1608]'
        and n.get('scrollable')=='true' and n.get('visible-to-user')=='true']
    if len(containers)!=1:raise DeviceUnavailable('list_scroll_container_unverified')
    try:actions=int(containers[0].get('actions',''))
    except ValueError:raise DeviceUnavailable('list_scroll_actions_missing') from None
    if actions<0:raise DeviceUnavailable('list_scroll_actions_missing')
    if actions&4096 or not actions&8192:return None
    rows=read_list(raw,camera)
    if not rows or not visible or visible[-1].thumbnail is None:return None
    if identity(rows[-1])!=identity(visible[-1]):return None  # stale native boundary hint
    keys=[(r.displayed_time,r.room,r.camera) for r in rows]
    if len(keys)!=len(set(keys)):raise DeviceUnavailable('ambiguous_same_second_events')
    return dict(kind='android_scroll_boundary',scope='rendered_day_snapshot',
                source_digest=source_digest(rows),source_rows=[asdict(r) for r in rows],
                tail=list(identity(rows[-1])),source_count=len(rows))
