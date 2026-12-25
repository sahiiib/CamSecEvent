"""Visual attestation for a WebView whose accessibility tree can lag its pixels."""
import base64
import io
import json
from pathlib import Path
import re
from PIL import Image,ImageOps,ImageStat
from aqara_device import DeviceUnavailable
from aqara_ui import Row,STAMP

PROFILE=Path(__file__).resolve().parents[1]/'config/aqara/navigation-6.4.8-720x1640.json'


class Screen:
    def __init__(self,png,ocr):
        self.png,self.ocr=png,ocr;self.image=Image.open(io.BytesIO(png)).convert('RGB')
        if self.image.size!=(720,1640):raise DeviceUnavailable('unreviewed_display_size')

    def words(self,box,psm=11):
        crop=self.image.crop(box).convert('L')
        if ImageStat.Stat(crop).mean[0]<128:crop=ImageOps.invert(crop)
        crop=crop.resize((crop.width*3,crop.height*3))
        result=[]
        for word in self.ocr.records(crop,psm):
            x=int(word['left'])/3+box[0];y=int(word['top'])/3+box[1]
            w=int(word['width'])/3;h=int(word['height'])/3
            result.append(dict(text=word['text'],confidence=word['confidence'],box=(x,y,x+w,y+h)))
        return result

    def lines(self,box,psm=11):
        groups=[]
        for word in sorted(self.words(box,psm),key=lambda w:(w['box'][1]+w['box'][3])/2):
            cy=(word['box'][1]+word['box'][3])/2
            if not groups or abs(cy-groups[-1][0])>9:groups.append((cy,[word]))
            else:groups[-1][1].append(word)
        lines=[]
        for _,words in groups:
            words.sort(key=lambda w:w['box'][0])
            lines.append(dict(text=' '.join(w['text'] for w in words),confidence=min(w['confidence'] for w in words),
              box=(min(w['box'][0] for w in words),min(w['box'][1] for w in words),max(w['box'][2] for w in words),max(w['box'][3] for w in words))))
        return lines

    def exact(self,box,text,psm=6):
        lines=self.lines(box,psm)
        return len(lines)==1 and lines[0]['text']==text and lines[0]['confidence']>=75

    def list_screen(self):
        return self.exact((100,90,605,170),'Video Event History')

    def icon(self,name):
        icon=json.loads(PROFILE.read_text())['icons'][name];box=icon['box']
        mask=Image.frombytes('1',(box[2]-box[0],box[3]-box[1]),base64.b64decode(icon['bits'])).convert('L')
        actual=self.image.crop(box).convert('L').point(lambda p:255 if p<180 else 0)
        a=list(actual.getdata());b=list(mask.getdata());union=sum(x>0 or y>0 for x,y in zip(a,b))
        if not union or sum(x>0 and y>0 for x,y in zip(a,b))/union<.90:raise DeviceUnavailable('navigation_icon_not_verified')
        return ((box[0]+box[2])//2,(box[1]+box[3])//2)

    def head(self):
        words=self.words((55,515,605,590),6)
        return (' '.join(w['text'] for w in words)==
                'Add "Video Event History" card to "Home" Add'
                and len(words)==8 and min(w['confidence'] for w in words)>=60
                and sum(w['confidence']>=80 for w in words)>=7)

    def month(self):
        # Fixed chrome, independent of the scrolled calendar grid below it.
        lines=self.lines((80,770,230,840),6)
        if len(lines)==1 and lines[0]['confidence']>=75 and re.fullmatch(r'\d{4}/\d{1,2}',lines[0]['text']):
            # An actual white sheet must be present; reject stale semantic labels.
            if min(self.image.getpixel((350,800)))>240:return tuple(map(int,lines[0]['text'].split('/')))
        return None

    def blue_calendar_day(self):
        # Large blue selection, excluding small event dots and the week strip.
        runs=[];start=None
        for y in range(845,1510):
            count=sum(b>180 and b-r>60 and b-g>40 for r,g,b in
                      (self.image.getpixel((x,y)) for x in range(24,696)))
            if count>=35 and start is None:start=y
            if (count<35 or y==1509) and start is not None:
                if y-start>=40:runs.append((start,y))
                start=None
        if len(runs)!=1:return None
        y1,y2=runs[0];cy=(y1+y2)//2
        xs=[x for x in range(24,696) if sum(
            b>180 and b-r>60 and b-g>40 for r,g,b in
            (self.image.getpixel((x,y)) for y in range(y1,y2)))/(y2-y1)>.60]
        # Blue digits/dots elsewhere are not a filled selection rectangle.
        if not xs or not 50<=max(xs)-min(xs)<=100:
            raise DeviceUnavailable('calendar_selection_shape_unverified')
        cx=(min(xs)+max(xs))//2
        words=self.words((cx-35,cy-18,cx+35,cy+18),6)
        if len(words)==1 and words[0]['text'].isdigit() and words[0]['confidence']>=75:
            return int(words[0]['text']),cx,cy
        raise DeviceUnavailable('selected_calendar_day_unreadable')

    def calendar_day(self,day,month):
        import calendar,statistics
        blue=self.blue_calendar_day()
        if blue and blue[0]==day:return blue[1:]
        offset=(calendar.monthrange(*month)[0]+1)%7
        anchors={}
        for w in self.words((24,845,696,1510),6):
            if not w['text'].isdigit() or w['confidence']<75:continue
            d=int(w['text']);box=w['box'];cx=(box[0]+box[2])/2;cy=(box[1]+box[3])/2
            if not 1<=d<=calendar.monthrange(*month)[1]:continue
            row,col=divmod(offset+d-1,7)
            if abs(cx-(72+col*96))<=25:anchors.setdefault(row,[]).append(cy)
        row,col=divmod(offset+day-1,7);ys={r:statistics.median(v) for r,v in anchors.items()}
        if row in ys:cy=ys[row]
        elif len(ys)>=2:
            first,last=min(ys),max(ys);step=(ys[last]-ys[first])/(last-first)
            if not 110<=step<=130:raise DeviceUnavailable('calendar_grid_unverified')
            cy=ys[first]+(row-first)*step
        else:raise DeviceUnavailable('calendar_grid_unverified')
        cx=72+col*96;cy=round(cy)
        words=self.words((cx-35,cy-18,cx+35,cy+18),6)
        if len(words)!=1 or words[0]['text']!=str(day) or words[0]['confidence']<75:
            raise DeviceUnavailable('calendar_day_ocr_ambiguous')
        return cx,cy

    def selected_day(self,day):
        candidates=[]
        for i in range(7):
            cx=round(720*(i+.5)/7);r,g,b=self.image.getpixel((cx,270))
            if b>180 and b-r>60 and b-g>40:candidates.append(cx)
        if len(candidates)!=1:return False
        cx=candidates[0];words=self.words((cx-38,275,cx+38,325),6)
        return len(words)==1 and words[0]['text']==str(day) and words[0]['confidence']>=75

    def face_filter(self):return self.exact((210,400,450,465),'Event Filtering')

    def face_checked(self):
        matches=[line for line in self.lines((35,470,600,1390)) if line['text']=='Face' and line['confidence']>=75]
        if len(matches)!=1:raise DeviceUnavailable('face_option_not_visible')
        box=matches[0]['box'];cy=round((box[1]+box[3])/2)
        colors=list(self.image.crop((625,cy-22,672,cy+23)).getdata())
        return sum(b>180 and b-r>60 and b-g>40 for r,g,b in colors)/len(colors)>.45

    def rows(self,camera):
        if not self.list_screen() or self.month() or self.face_filter():raise DeviceUnavailable('visual_list_not_verified')
        lines=self.lines((124,470,630,1585))
        rows=[]
        for i,line in enumerate(lines):
            match=STAMP.fullmatch(line['text'])
            if not match:
                if camera in line['text'] and (' AM' in line['text'] or ' PM' in line['text']):
                    raise DeviceUnavailable('event_metadata_ocr_ambiguous')
                continue
            if match[3].strip()!=camera:continue
            if (line['box'][1]<540 and (i==0 or lines[i-1]['box'][1]<=470)) or (line['confidence']<75 and line['box'][1]>1450):
                continue  # clipped edge row will be revisited by overlapping scrolls
            if line['confidence']<75:
                x1,y1,x2,y2=line['box']
                crop=self.image.crop((124,max(470,int(y1)-8),min(630,int(x2)+15),min(1585,int(y2)+8))).convert('L')
                variants=[crop.resize((crop.width*2,crop.height*2)),
                          crop.point(lambda p:255 if p>220 else 0).resize((crop.width*3,crop.height*3))]
                confirmed=False
                for variant in variants:
                    words=self.ocr.records(variant,6)
                    if (words and ' '.join(w['text'] for w in words)==line['text']
                            and min(w['confidence'] for w in words)>=75):
                        confirmed=True;break
                if not confirmed:raise DeviceUnavailable('event_metadata_ocr_low_confidence')
            if i==0:raise DeviceUnavailable('event_title_missing')
            title=lines[i-1]
            if title['text']=='Automation recording' and i>=2:
                first=lines[i-2]
                if (first['confidence']>=75 and first['text'].endswith(' detected |')
                        and 0<title['box'][1]-first['box'][3]<35):
                    title=dict(title,text=first['text']+' '+title['text'])
            if title['confidence']<75 or not (title['text'].endswith(' detected') or title['text'].endswith(' detected | Automation recording')) or not 0<line['box'][1]-title['box'][3]<65:
                raise DeviceUnavailable('face_title_ocr_ambiguous')
            if abs(line['box'][0]-128)>20:raise DeviceUnavailable('unreviewed_list_layout')
            # Reviewed card layout: image below the timestamp, away from menus.
            top=round(line['box'][3]+20);bounds=(128,top,414,top+160)
            if top+160>=1585:bounds=None
            rows.append(Row(title['text'],match[1],match[2].strip(),camera,bounds))
        return rows


class VisualNavigator:
    """Screenshots attest every action; XML is never sufficient to locate a tap."""
    def __init__(self,device,touch,camera,ocr):
        self.device,self.touch,self.camera,self.ocr=device,touch,camera,ocr
        self.face_verified=False;self.day=None

    def screen(self):
        from aqara_playback import foreground
        from aqara_device import PACKAGE
        if not foreground(self.device).startswith(PACKAGE+'/'):raise DeviceUnavailable('aqara_not_foreground')
        return Screen(self.device.screen(),self.ocr)

    def wait(self,predicate,timeout=12):
        import time
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            screen=self.screen()
            if predicate(screen):return screen
            time.sleep(.3)
        raise DeviceUnavailable('visual_transition_not_verified')

    def open_panel(self,icon,predicate):
        for _ in range(3):
            screen=self.screen()
            if predicate(screen):return screen
            if not screen.list_screen() or screen.month() or screen.face_filter():
                raise DeviceUnavailable('unexpected_navigation_screen')
            self.touch.tap(*screen.icon(icon))
            try:return self.wait(predicate,4)
            except DeviceUnavailable as error:
                if str(error)!='visual_transition_not_verified':raise
        raise DeviceUnavailable('visual_transition_not_verified')

    def choose_calendar_day(self,day,month):
        for _ in range(3):
            screen=self.screen()
            if screen.list_screen() and not screen.month() and screen.selected_day(day):return screen
            if screen.month()!=month:raise DeviceUnavailable('calendar_changed_before_selection')
            self.touch.tap(*screen.calendar_day(day,month))
            try:return self.wait(lambda s:s.list_screen() and not s.month() and s.selected_day(day),4)
            except DeviceUnavailable as error:
                if str(error)!='visual_transition_not_verified':raise
        raise DeviceUnavailable('calendar_selection_transition_failed')

    def verify_face(self):
        import time
        from aqara_navigation import parsed
        self.face_verified=False
        screen=self.screen()
        if screen.month():
            # Dismiss by selecting the already selected calendar day.
            selected=screen.blue_calendar_day()
            if selected is None:raise DeviceUnavailable('calendar_resume_ambiguous')
            screen=self.choose_calendar_day(selected[0],screen.month())
        if not screen.face_filter():
            if not screen.list_screen():raise DeviceUnavailable('start_at_event_list')
            screen=self.open_panel('filter',lambda s:s.face_filter())
        for _ in range(8):
            try:checked=screen.face_checked()
            except DeviceUnavailable as error:
                if str(error)!='face_option_not_visible':raise
                self.touch.swipe(450,1260,450,700,.6);time.sleep(.5);screen=self.screen();continue
            if not checked:raise DeviceUnavailable('face_only_filter_required')
            root=parsed(self.device.hierarchy());parents={c:p for p in root.iter() for c in p}
            checks=[n for n in root.iter('node') if n.get('text')=='guard-aivideo-checked']
            if len(checks)!=1:raise DeviceUnavailable('face_only_filter_required')
            row=parents[parents[checks[0]]]
            if not any(n.get('text')=='Face' for n in row.iter('node')):raise DeviceUnavailable('face_only_filter_required')
            screen=self.screen()
            if not screen.face_filter() or not screen.face_checked() or not screen.exact((380,1470,650,1535),'OK'):
                raise DeviceUnavailable('filter_changed')
            self.touch.tap(520,1503);self.wait(lambda s:s.list_screen() and not s.face_filter())
            self.face_verified=True;return
        raise DeviceUnavailable('face_filter_scroll_limit')

    def select_day(self,value):
        from datetime import date
        import time
        wanted=date.fromisoformat(value)
        if not self.face_verified:raise DeviceUnavailable('face_filter_unverified')
        screen=self.screen()
        if not screen.month():
            if not screen.list_screen():raise DeviceUnavailable('not_event_list')
            screen=self.open_panel('calendar',lambda s:s.month() is not None)
        for _ in range(13):
            month=screen.month()
            if month==(wanted.year,wanted.month):
                self.choose_calendar_day(wanted.day,month);break
            # Reviewed arrow positions within the OCR-verified month header.
            self.touch.tap(52 if month>(wanted.year,wanted.month) else 253,804)
            screen=self.wait(lambda s:s.month() is not None and s.month()!=month)
        else:raise DeviceUnavailable('calendar_month_limit')
        self.wait(lambda s:s.list_screen() and not s.month() and s.selected_day(wanted.day))
        self.day=value;self._end_evidence=None;time.sleep(.5)
        # Ensure a same-day rescan starts at the head, not a remembered scroll offset.
        for _ in range(100):
            screen=self.screen()
            if screen.head():
                return
            screen.rows(self.camera)
            self.touch.swipe(550,700,550,1430,.6);time.sleep(.5)
        raise DeviceUnavailable('list_head_scroll_limit')

    def snapshot(self):
        from datetime import date
        import hashlib
        if not self.face_verified or not self.day:raise DeviceUnavailable('scan_context_unverified')
        screen=self.screen()
        if not screen.selected_day(date.fromisoformat(self.day).day):raise DeviceUnavailable('selected_day_changed')
        rows=screen.rows(self.camera)
        lines=screen.lines((50,470,670,1580))
        return {'screen_sha256':hashlib.sha256(screen.png).hexdigest(),
                'labels':[l['text'] for l in lines if l['confidence']>=75]},rows

    def terminal(self,raw,rows):
        import time
        from aqara_boundary import native_boundary,identity
        if not rows:return 'No matching results found' in raw['labels']
        candidate=native_boundary(self.device.hierarchy(),rows,self.camera)
        if candidate is None:
            self._end_evidence=None;return False
        cached=getattr(self,'_end_evidence',None)
        if cached and cached['day']==self.day and cached['source_digest']==candidate['source_digest'] and time.monotonic()-cached['verified_at']<30:
            candidate['verified']=True;candidate['probe']='reverse_return_and_two_settled_reads'
            raw['boundary']=candidate;return True
        # A working reverse gesture must leave the boundary, restoring forward
        # movement. Native action flags can lag; fresh pixels attest departure.
        # Stationary pixels or a lost UHID gesture are insufficient.
        original=tuple(identity(r) for r in rows)
        departed=False
        for _ in range(3):
            self._guard_scroll();self.touch.swipe(550,950,550,1300,.8);time.sleep(.8)
            _,away=self.snapshot()
            if tuple(identity(r) for r in away)!=original:
                departed=True;break
        if not departed:raise DeviceUnavailable('boundary_reverse_probe_failed')
        restored=None
        for _ in range(5):
            self.scroll();_,after=self.snapshot()
            restored=native_boundary(self.device.hierarchy(),after,self.camera)
            if restored:
                if restored['source_digest']!=candidate['source_digest'] or tuple(identity(r) for r in after)!=original:
                    raise DeviceUnavailable('boundary_changed_during_probe')
                break
        if restored is None:raise DeviceUnavailable('boundary_return_probe_failed')
        # Allow lazy loading to finish; require two fresh native + visual readings.
        for _ in range(2):
            time.sleep(3);_,after=self.snapshot()
            confirmed=native_boundary(self.device.hierarchy(),after,self.camera)
            if not confirmed or confirmed['source_digest']!=candidate['source_digest'] or tuple(identity(r) for r in after)!=original:
                raise DeviceUnavailable('boundary_changed_during_settle')
        self._end_evidence=dict(day=self.day,source_digest=candidate['source_digest'],verified_at=time.monotonic())
        candidate['verified']=True;candidate['probe']='reverse_return_and_two_settled_reads'
        raw['boundary']=candidate;return True

    def _guard_scroll(self):
        from datetime import date
        if not self.face_verified or not self.day:raise DeviceUnavailable('scan_context_unverified')
        screen=self.screen()
        if (not screen.list_screen() or screen.month() or screen.face_filter()
                or not screen.selected_day(date.fromisoformat(self.day).day)):
            raise DeviceUnavailable('scroll_context_changed')

    def scroll(self):
        import time
        self._guard_scroll()
        self.touch.swipe(550,1350,550,1000,.8);time.sleep(.6)

    def open_row(self,expected):
        import time
        from aqara_playback import foreground,ALBUM
        from aqara_device import PACKAGE
        for attempt in range(3):
            _,rows=self.snapshot()
            matches=[r for r in rows if (r.title,r.displayed_time,r.room,r.camera)==
                     (expected.title,expected.displayed_time,expected.room,expected.camera)]
            if len(matches)!=1 or matches[0].thumbnail is None:raise DeviceUnavailable('event_row_ambiguous_or_hidden')
            x1,y1,x2,y2=matches[0].thumbnail;self.touch.tap((x1+x2)//2,(y1+y2)//2)
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                try:
                    if foreground(self.device)==PACKAGE+'/'+ALBUM:return
                except DeviceUnavailable as error:
                    if str(error) not in ('foreground_ambiguous','foreground_unavailable'):raise
                time.sleep(.3)
        raise DeviceUnavailable('player_open_not_verified')
