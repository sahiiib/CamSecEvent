"""Owned persistent read-only UIAutomator reader; fresh XML per random request."""
import hashlib
import json
from pathlib import Path
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from uuid import uuid4
from aqara_device import AqaraDevice,DeviceUnavailable,PACKAGE
from aqara_playback import foreground


class SnapshotDevice(AqaraDevice):
    def __init__(self,serial,build_directory):
        super().__init__(serial);self.build=Path(build_directory);self.remote=None;self.process=None;self.prefix=None

    def __enter__(self):
        manifest=json.loads((self.build/'build.json').read_text());jar=self.build/'snapshot.jar'
        actual={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(__file__).resolve().parent/'reader').glob('*.java')}
        if manifest['sources']!=actual or manifest['sha256']!=hashlib.sha256(jar.read_bytes()).hexdigest():
            raise ValueError('reader_build_outdated_or_changed')
        token=uuid4().hex;self.prefix='/data/local/tmp/camsecevent-'+token
        self.remote=self.prefix+'.jar'
        try:
            self._run('push',str(jar),self.remote,timeout=30)
            self.process=subprocess.Popen(['adb','-s',self.serial,'shell','uiautomator','runtest',
                '/system/framework/android.test.base.jar','/system/framework/android.test.runner.jar',self.remote,
                '-c','SnapshotTest#testServe','-e','session',token,'-e','disable_ime','false'],
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            process=self.process
            def drain():
                for _ in process.stdout:pass
            threading.Thread(target=drain,daemon=True).start()
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                if self._optional(self.prefix+'.ready')==b'ready':return self
                if self.process.poll() is not None:break
                time.sleep(.2)
            raise DeviceUnavailable('snapshot_reader_start_failed')
        except BaseException:self.close();raise

    def _optional(self,path):
        # All paths are derived exclusively from UUIDs owned by this reader.
        return self._shell('sh','-c','if test -f '+path+'; then cat '+path+'; fi')

    def _request(self,value):
        self._shell('sh','-c','umask 077; printf %s '+value+' > '+self.prefix+'.request.part; mv '+
                    self.prefix+'.request.part '+self.prefix+'.request')

    def hierarchy(self,expected_package=PACKAGE):
        # Activity focus may switch before accessibility publishes its new window.
        # Retry reads only; never reuse a prior XML or send input during transition.
        deadline=time.monotonic()+8
        while True:
            try:return self._hierarchy_once(expected_package)
            except DeviceUnavailable as error:
                if str(error)!='snapshot_expected_window_missing' or time.monotonic()>=deadline:raise
                time.sleep(.3)

    def _hierarchy_once(self,expected_package=PACKAGE):
        if expected_package not in (PACKAGE,'com.android.intentresolver'):raise ValueError('unapproved_snapshot_package')
        if not self.process or self.process.poll() is not None:raise DeviceUnavailable('snapshot_reader_not_started')
        before=foreground(self)
        if not before.startswith(expected_package+'/'):raise DeviceUnavailable('snapshot_foreground_mismatch')
        token=uuid4().hex;remote=self.prefix+'-'+token+'.xml'
        try:
            self._request(token);deadline=time.monotonic()+12;raw=b''
            while time.monotonic()<deadline:
                if self._optional(remote+'.error'):raise DeviceUnavailable('window_snapshot_failed')
                raw=self._optional(remote)
                if raw:break
                if self.process.poll() is not None:raise DeviceUnavailable('snapshot_reader_stopped')
                time.sleep(.1)
            if not raw:raise DeviceUnavailable('snapshot_deadline')
            if len(raw)>2097152:raise DeviceUnavailable('hierarchy_too_large')
            try:root=ET.fromstring(raw)
            except ET.ParseError:raise DeviceUnavailable('hierarchy_invalid') from None
            if root.tag!='hierarchy' or expected_package not in {n.get('package') for n in root.iter('node')}:
                raise DeviceUnavailable('snapshot_expected_window_missing')
            if foreground(self)!=before:raise DeviceUnavailable('snapshot_foreground_changed')
            return raw
        finally:
            try:self._shell('rm','-f',remote,remote+'.part',remote+'.error')
            except DeviceUnavailable:pass

    def close(self):
        if self.process:
            try:
                self._request('STOP');self.process.wait(timeout=4)
            except (DeviceUnavailable,subprocess.TimeoutExpired):
                self.process.terminate()
                try:self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
            self.process=None
        if self.remote:
            try:self._shell('rm','-f',self.remote,self.prefix+'.ready',self.prefix+'.request',self.prefix+'.request.part')
            except DeviceUnavailable:pass
            self.remote=None

    def __exit__(self,*args):self.close()
