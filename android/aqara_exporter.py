"""Export only the selected, re-verified old Face event. No network/upload APIs."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import time
from aqara_device import DeviceUnavailable,PACKAGE
from aqara_ui import inventory,capture_download
from aqara_playback import PlayerReader,LocalOCR,foreground,CHOOSER
from aqara_navigation import share_filename,close_share
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'function'))
from archive_contract import ui_event_document,binding_digest,clip_document


def probe_video(path):
    try:
        result=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration,size:stream=codec_type',
            '-of','json',str(path)],stdin=subprocess.DEVNULL,capture_output=True,timeout=15,check=True)
        if len(result.stdout)>100000: raise ValueError()
        value=json.loads(result.stdout);duration=float(value['format']['duration'])
        if not 0<duration<=180 or not any(s['codec_type']=='video' for s in value['streams']): raise ValueError()
        if int(value['format']['size'])!=Path(path).stat().st_size: raise ValueError()
        return duration
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError):
        raise DeviceUnavailable('invalid_export_media') from None


class Exporter:
    def __init__(self,device,touch,camera,export_root,private_directory,ocr_root,navigator):
        self.device,self.touch,self.camera=device,touch,camera
        self.export_root,self.private_directory=export_root,Path(private_directory)
        self.navigator=navigator
        self.player=PlayerReader(device,touch,LocalOCR(ocr_root))

    def export(self,row,day):
        before=inventory(self.device,self.export_root)
        self.navigator.open_row(row)
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            if foreground(self.device)==PACKAGE+'/com.lumi.module.camera.aqara.album.AlbumActivity': break
            time.sleep(.3)
        observed=self.player.verified(row,day,allow_label_change=True)
        exact=replace(row,title=observed.title)
        self.player.act('share',exact,day)
        # Preparing the native share preview can download the source video first.
        # Do not repeat Share while that asynchronous operation is in flight.
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            try:
                if foreground(self.device)==CHOOSER:break
            except DeviceUnavailable as error:
                if str(error) not in ('foreground_ambiguous','foreground_unavailable'):raise
            time.sleep(.3)
        filename,_=share_filename(self.device)
        close_share(self.device,self.touch)
        if self.player.verified(exact,day)!=observed: raise DeviceUnavailable('playback_changed_after_share')
        self.player.act('download',exact,day)
        # Return to the list only after observing the same selected event again.
        if self.player.verified(exact,day)!=observed: raise DeviceUnavailable('playback_changed_after_download')
        for attempt in range(3):
            self.player.act('back',exact,day)
            time.sleep(.6)
            if foreground(self.device)!=PACKAGE+'/com.lumi.module.camera.aqara.album.AlbumActivity':break
        self.navigator.snapshot()  # prove return to the same scan day before continuing
        binding=dict(method='aqara_share_filename_v1',source_filename=filename,
                     displayed_at=observed.local_time,list_title=row.title,playback_title=observed.title,
                     room=observed.room,ui_profile='aqara-6.4.8-720x1640')
        document=ui_event_document(binding,self.camera)
        receipt=capture_download(self.device,self.export_root,before,filename,self.private_directory)
        path=self.private_directory/receipt['local_file'];duration=probe_video(path)
        evidence=dict(source_event_id=document['source_event_id'],camera=self.camera,started_at=None,ended_at=None,
                      identity_basis='aqara_ui_binding',source_binding_sha256=binding_digest(binding),duration_seconds=duration,
                      sha256=receipt['sha256'],size=receipt['size'])
        clip_document(dict(evidence,sha256=receipt['sha256'],size=receipt['size']),document)
        return document,path,evidence
