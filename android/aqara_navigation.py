"""Guarded navigation of observed Aqara Face list/calendar and Android Share sheet."""
import time
import xml.etree.ElementTree as ET
from aqara_device import DeviceUnavailable,EXPORT_NAME
from aqara_ui import rectangle
from aqara_playback import foreground,CHOOSER


def parsed(raw):
    if len(raw)>2097152: raise DeviceUnavailable('hierarchy_too_large')
    try: return ET.fromstring(raw)
    except ET.ParseError: raise DeviceUnavailable('hierarchy_invalid') from None


def visible(root,text=None):
    return [n for n in root.iter('node') if rectangle(n) and (text is None or n.get('text')==text)]


def one(nodes,code='navigation_ambiguous'):
    if len(nodes)!=1: raise DeviceUnavailable(code)
    return nodes[0]


def center(node):
    box=rectangle(node)
    if not box: raise DeviceUnavailable('hidden_control')
    return ((box[0]+box[2])//2,(box[1]+box[3])//2)


def share_filename(device):
    if foreground(device)!=CHOOSER: raise DeviceUnavailable('not_share_chooser')
    root=parsed(device.hierarchy('com.android.intentresolver'))
    names=[n.get('text') for n in visible(root) if EXPORT_NAME.fullmatch(n.get('text',''))]
    name=one(names,'share_filename_ambiguous')
    if foreground(device)!=CHOOSER: raise DeviceUnavailable('share_changed')
    return name,root


def close_share(device,touch):
    # Only this narrowly scoped system chooser action is allowed outside Aqara.
    _,root=share_filename(device)
    candidates=[n for n in root.iter('node') if rectangle(n) and (n.get('content-desc') in ('Close','Cancel') or (n.get('content-desc')=='close' and n.get('resource-id')=='com.android.intentresolver:id/closeButton'))]
    node=one(candidates,'share_close_unverified')
    if foreground(device)!=CHOOSER: raise DeviceUnavailable('share_changed')
    x,y=center(node);touch.contact(x,y,True)
    try: time.sleep(.1)
    finally: touch.contact(x,y,False)
    time.sleep(.5)
