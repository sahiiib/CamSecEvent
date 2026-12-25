"""Observed Aqara 6.4.8 list reader and local export evidence boundary.

No cloud clients, EDS, fabricated source IDs or implicit timestamp conversion.
A list observation is not yet a canonical archive event. Player automation stays
blocked until a verified semantic/visual player driver is available.
"""
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET
from uuid import uuid4
from aqara_device import DeviceUnavailable, PACKAGE

BOUNDS = re.compile(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]')
STAMP = re.compile(r'(\d{1,2}:\d{2}:\d{2} [AP]M)\s*\|\s*([^|]+)\s*\|\s*([^|]+)')


def rectangle(node):
    if node.get('visible-to-user') == 'false':
        return None
    match = BOUNDS.fullmatch(node.get('bounds', ''))
    if not match:
        return None
    x1, y1, x2, y2 = map(int, match.groups())
    return (x1, y1, x2, y2) if 0 <= x1 < x2 <= 720 and 0 <= y1 < y2 <= 1608 else None


@dataclass(frozen=True)
class Row:
    title: str
    displayed_time: str
    room: str
    camera: str
    thumbnail: tuple | None

    @property
    def event_type(self):
        # An arbitrary title/name is not proof of a known-face classification.
        return 'unknown_face' if self.title == 'Unknown person detected' else None


def normalize_title(text):
    # The reviewed subtitle separator is a full-width bar in accessibility XML
    # and an ASCII bar with spaces in OCR. Preserve words; normalize only layout.
    return ' '.join(text.replace('｜',' | ').split())


def read_list(raw, camera):
    if len(raw) > 2 * 1024 * 1024:
        raise DeviceUnavailable('hierarchy_too_large')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise DeviceUnavailable('hierarchy_invalid') from None
    visible_titles = [n for n in root.iter('node') if n.get('text') == 'Video Event History'
                      and n.get('package') == PACKAGE and rectangle(n)]
    if len(visible_titles) != 1:
        raise DeviceUnavailable('event_list_not_verified')
    if any(rectangle(n) and (n.get('text')=='Event Filtering' or
           re.fullmatch(r'\d{4}/\d{1,2}',n.get('text',''))) for n in root.iter('node')):
        raise DeviceUnavailable('list_obscured')
    rows = []
    for parent in root.iter('node'):
        children = list(parent)
        if len(children) not in (2,3):
            continue
        title, stamp = children[:2]
        thumbnail = children[2] if len(children)==3 else None
        if (title.get('class') != 'android.widget.TextView'
                or stamp.get('class') != 'android.widget.TextView'
                or (thumbnail is not None and thumbnail.get('class') != 'android.widget.Image')
                or any(n.get('package') != PACKAGE for n in children)):
            continue
        match = STAMP.fullmatch(stamp.get('text', ''))
        if not match or match[3].strip() != camera:
            continue
        try:
            datetime.strptime(match[1], '%I:%M:%S %p')
        except ValueError:
            raise DeviceUnavailable('event_time_invalid') from None
        bounds = rectangle(thumbnail) if thumbnail is not None else None
        # Hidden WebView children and partially clipped thumbnails are not targets.
        if (not rectangle(title) or not rectangle(stamp) or not bounds or bounds[3] >= 1608
                or rectangle(title)[1] < 460 or bounds[1] < 460):
            bounds = None
        rows.append(Row(normalize_title(title.get('text', '')), match[1], match[2].strip(), camera, bounds))
    return rows


class ListReader:
    def __init__(self, device, touch, camera):
        self.device, self.touch, self.camera = device, touch, camera

    def observe(self):
        return read_list(self.device.hierarchy(), self.camera)

    def open_row(self, expected):
        # Re-read immediately: never click a coordinate from an old screenshot.
        matches = [r for r in self.observe() if (r.title, r.displayed_time, r.room, r.camera) ==
                   (expected.title, expected.displayed_time, expected.room, expected.camera)]
        if len(matches) != 1 or matches[0].thumbnail is None:
            raise DeviceUnavailable('event_row_ambiguous_or_hidden')
        x1, y1, x2, y2 = matches[0].thumbnail
        self.touch.tap((x1+x2)//2, (y1+y2)//2)

    def download(self):
        raise DeviceUnavailable('player_selector_not_verified')


def inventory(device, export_root):
    return {name: tuple(device.signature(export_root, name)) for name in device.exports(export_root)}


def capture_download(device, export_root, before, expected_name, private_directory,
                     timeout=90, settle_seconds=6):
    """After supervised Download, capture only the filename observed in Share.

    A changed filename alone does not establish identity. The caller must observe
    the exact filename on the selected event's Share sheet, without sending it.
    Writes a private evidence receipt, NOT an uploadable event/clip manifest.
    Same-name unchanged downloads are inconclusive, not guessed as a success.
    """
    from aqara_device import EXPORT_NAME
    if not EXPORT_NAME.fullmatch(expected_name):
        raise ValueError('invalid_export_name')
    if not 6 <= settle_seconds <= timeout <= 180:
        raise ValueError('invalid_capture_deadline')
    destination = Path(private_directory).resolve()
    if destination.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError('private_evidence_must_be_outside_repository')
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.stat().st_mode & 0o077:
        raise ValueError('private_evidence_directory_permissions')
    before = {name: tuple(signature) for name, signature in before.items()}
    deadline = time.monotonic() + timeout
    prior = None
    stable_since = None
    while time.monotonic() < deadline:
        after = inventory(device, export_root)
        changed = {name: signature for name, signature in after.items() if before.get(name) != signature}
        if set(changed) - {expected_name} or set(before) - set(after):
            raise DeviceUnavailable('concurrent_export_or_deletion')
        signature = changed.get(expected_name)
        now = time.monotonic()
        if signature is None or signature != prior:
            prior, stable_since = signature, now
        elif now - stable_since >= settle_seconds:
            token = uuid4().hex
            path = destination / (token + '.mp4')
            device.pull(export_root, expected_name, path, signature)
            # Detect a second export that appeared during the copy as well.
            if inventory(device, export_root) != after:
                path.unlink(missing_ok=True)
                raise DeviceUnavailable('concurrent_export_or_deletion')
            receipt = {'status': 'local_capture_needs_identity_review',
                       'observed_share_filename': expected_name, 'local_file': path.name,
                       'size': signature[0], 'sha256': signature[3],
                       'canonical_event_id': None, 'clip_start': None, 'clip_end': None,
                       'upload_ready': False}
            receipt_path = destination / (token + '.observation.json')
            with receipt_path.open('x', encoding='utf-8') as stream:
                receipt_path.chmod(0o600)
                json.dump(receipt, stream, sort_keys=True)
            return receipt
        time.sleep(min(1, max(0, deadline-time.monotonic())))
    raise DeviceUnavailable('export_not_proven_before_deadline')
