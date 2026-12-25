"""Local-only playback recognition for the reviewed portrait Aqara 6.4.8 profile."""
import base64
import csv
from dataclasses import dataclass, replace
from datetime import datetime
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time
from PIL import Image, ImageOps
from aqara_device import DeviceUnavailable, PACKAGE, EXPORT_NAME

ALBUM = 'com.lumi.module.camera.aqara.album.AlbumActivity'
CHOOSER = 'com.android.intentresolver/.ChooserActivity'
PROFILE = Path(__file__).resolve().parents[1]/'config/aqara/player-6.4.8-720x1640.json'


def foreground(device):
    lines = [line for line in device._shell('dumpsys','activity','activities').decode().splitlines()
             if 'topResumedActivity=' in line]
    if len(lines)!=1:
        raise DeviceUnavailable('foreground_ambiguous')
    match=re.search(r'\bu\d+ ([\w.]+/[\w.$]+)',lines[0])
    if not match: raise DeviceUnavailable('foreground_unavailable')
    return match[1]


@dataclass(frozen=True)
class Playback:
    title: str
    local_time: str  # source display, explicitly timezone-unverified
    room: str
    camera: str

    def matches(self,row,day):
        stamp=datetime.fromisoformat(self.local_time)
        return (stamp.date().isoformat()==day and stamp.strftime('%I:%M:%S %p').lstrip('0')==row.displayed_time.lstrip('0')
                and self.title==row.title and self.room==row.room and self.camera==row.camera)


def parse_playback(lines):
    if len(lines)!=2: raise DeviceUnavailable('playback_text_ambiguous')
    title=lines[0].strip()
    match=re.fullmatch(r'(\d{1,2}/\d{1,2}/\d{4},? \d{1,2}:\d{2}:\d{2} [AP]M)\s*\|\s*([^|]+)\s*\|\s*([^|]+)',lines[1].strip())
    if not title or not match: raise DeviceUnavailable('playback_text_unreadable')
    try: stamp=datetime.strptime(match[1].replace(',',''),'%m/%d/%Y %I:%M:%S %p')
    except ValueError: raise DeviceUnavailable('playback_time_invalid') from None
    return Playback(title,stamp.isoformat(),match[2].strip(),match[3].strip())


class LocalOCR:
    def __init__(self,root):
        self.root=Path(root).resolve()

    def records(self,picture,psm=6):
        data=io.BytesIO();picture.save(data,format='PNG')
        env=dict(os.environ,LD_LIBRARY_PATH=str(self.root/'usr/lib'),
                 TESSDATA_PREFIX=str(self.root/'usr/share/tessdata'),OMP_THREAD_LIMIT='1')
        try:
            result=subprocess.run([str(self.root/'usr/bin/tesseract'),'stdin','stdout','-l','eng','--psm',str(psm),'tsv'],
                input=data.getvalue(),capture_output=True,timeout=8,env=env,check=True)
        except (OSError,subprocess.SubprocessError): raise DeviceUnavailable('local_ocr_unavailable') from None
        if len(result.stdout)>100000: raise DeviceUnavailable('ocr_output_limit')
        records=[]
        for word in csv.DictReader(io.StringIO(result.stdout.decode()),delimiter='\t',quoting=csv.QUOTE_NONE):
            text=word.get('text','').strip()
            if not text: continue
            word['confidence']=float(word['conf']);word['text']=text
            records.append(word)
        return records

    def lines(self,picture):
        groups={}
        for word in self.records(picture):
            if word['confidence']<75: raise DeviceUnavailable('ocr_low_confidence')
            text=word['text']
            key=tuple(word[k] for k in ('block_num','par_num','line_num'))
            groups.setdefault(key,[]).append(text)
        return [' '.join(words) for words in groups.values()]


class PlayerReader:
    def __init__(self,device,touch,ocr,profile=PROFILE):
        self.device,self.touch,self.ocr=device,touch,ocr
        self.profile=json.loads(Path(profile).read_text())

    def recognize(self,png):
        image=Image.open(io.BytesIO(png));image.load()
        if image.size!=tuple(self.profile['size']): raise DeviceUnavailable('unreviewed_display_size')
        gray=image.convert('L')
        for icon in self.profile['icons'].values():
            x1,y1,x2,y2=icon['box'];size=(x2-x1,y2-y1)
            expected=Image.frombytes('1',size,base64.b64decode(icon['bits'])).convert('L')
            actual=gray.crop(icon['box']).point(lambda p:255 if p>200 else 0)
            a=list(actual.getdata());b=list(expected.getdata())
            # White-stroke intersection also rejects blank black regions.
            union=sum(x>0 or y>0 for x,y in zip(a,b));intersection=sum(x>0 and y>0 for x,y in zip(a,b))
            if not union or intersection/union<.90: raise DeviceUnavailable('player_controls_not_visible')
        crop=ImageOps.invert(image.convert('RGB')).crop((35,1160,690,1280)).resize((1965,360))
        return parse_playback(self.ocr.lines(crop))

    def read(self):
        if foreground(self.device)!=PACKAGE+'/'+ALBUM: raise DeviceUnavailable('not_playback_activity')
        result=self.recognize(self.device.screen())
        if foreground(self.device)!=PACKAGE+'/'+ALBUM: raise DeviceUnavailable('playback_changed')
        return result

    def reveal(self):
        # Safe empty margin in the reviewed album profile only; never another screen.
        if foreground(self.device)!=PACKAGE+'/'+ALBUM: raise DeviceUnavailable('not_playback_activity')
        self.touch.tap(360,1050)
        time.sleep(.2)

    def verified(self,row,day,timeout=12,allow_label_change=False):
        deadline=time.monotonic()+timeout
        last=None
        while time.monotonic()<deadline:
            try:
                observed=self.read()
                comparison=replace(row,title=observed.title) if allow_label_change else row
                if not observed.matches(comparison,day): raise DeviceUnavailable('playback_event_mismatch')
                if observed==last: return observed
                last=observed
            except DeviceUnavailable as error:
                if str(error) in ('playback_event_mismatch','not_playback_activity','playback_changed'): raise
                last=None
                if str(error)=='player_controls_not_visible': self.reveal()
            time.sleep(.25)
        raise DeviceUnavailable('playback_not_verified')

    def act(self,action,row,day):
        if action not in ('back','download','share'): raise ValueError('unapproved_player_action')
        observed=self.verified(row,day)
        box=self.profile['icons'][action]['box']
        self.touch.tap((box[0]+box[2])//2,(box[1]+box[3])//2)
        return observed
