#!/usr/bin/env python3
"""Read-only Aqara device boundary. No taps, settings changes, upload or EDS access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import xml.etree.ElementTree as ET
from uuid import uuid4

PACKAGE = 'com.lumiunited.aqarahome.play'
EXPORT_ROOT = re.compile(r'/sdcard/DCIM/AqaraHome/Camera/[A-Za-z0-9._-]+')
EXPORT_NAME = re.compile(r'camera_[0-9]{10,20}\.mp4')


class DeviceUnavailable(RuntimeError):
    pass


class AqaraDevice:
    def __init__(self, serial):
        if not isinstance(serial,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',serial):
            raise ValueError('invalid_device_serial')
        self.serial=serial

    @staticmethod
    def discover():
        try:
            result=subprocess.run(['adb','devices'],stdin=subprocess.DEVNULL,capture_output=True,timeout=10,check=True,text=True)
        except (subprocess.SubprocessError,OSError):
            raise DeviceUnavailable('adb_unavailable') from None
        rows=[line.split() for line in result.stdout.splitlines()[1:] if line.strip()]
        if len(rows)!=1 or len(rows[0])!=2 or rows[0][1]!='device':
            raise DeviceUnavailable('one_authorized_device_required')
        return AqaraDevice(rows[0][0])

    def _run(self, *args, timeout=15):
        try:
            result=subprocess.run(['adb','-s',self.serial,*args],stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout,check=True)
        except (subprocess.SubprocessError,OSError):
            raise DeviceUnavailable('device_command_failed') from None
        return result.stdout

    def _shell(self, *args, timeout=15):
        return self._run('shell',shlex.join(args),timeout=timeout)

    def hierarchy(self, expected_package=PACKAGE):
        if expected_package not in (PACKAGE, 'com.android.intentresolver'):
            raise ValueError('unapproved_snapshot_package')
        # A failed UI dump can leave the previous dump intact. Never reuse its path.
        remote='/sdcard/camsecevent-'+uuid4().hex+'.private.xml'
        try:
            output=self._shell('uiautomator','dump',remote,timeout=25)
            if b'UI hierchary dumped to:' not in output or b'ERROR:' in output:
                raise DeviceUnavailable('hierarchy_unavailable')
            raw=self._shell('cat',remote)
            if len(raw)>2*1024*1024:
                raise DeviceUnavailable('hierarchy_too_large')
            try:
                root=ET.fromstring(raw)
            except ET.ParseError:
                raise DeviceUnavailable('hierarchy_invalid') from None
            packages={node.get('package') for node in root.iter('node') if node.get('package')}
            if root.tag!='hierarchy' or expected_package not in packages:
                raise DeviceUnavailable('aqara_not_foreground')
            return raw
        finally:
            try:
                self._shell('rm','-f',remote)
            except DeviceUnavailable:
                pass  # USB loss must not hide the primary failure.

    def screen(self):
        raw=self._run('exec-out','screencap','-p')
        if not raw.startswith(b'\x89PNG\r\n\x1a\n') or len(raw)>16*1024*1024:
            raise DeviceUnavailable('screenshot_invalid')
        # A USB stream can terminate early while adb still exits successfully.
        # Never expose a header-only/truncated frame to an action guard or OCR.
        import io
        from PIL import Image
        try:
            if not raw.endswith(b'\x00\x00\x00\x00IEND\xaeB\x60\x82'):
                raise ValueError('missing_png_end')
            with Image.open(io.BytesIO(raw)) as frame:
                if frame.format!='PNG' or frame.width*frame.height>16*1024*1024:
                    raise ValueError('unbounded_frame')
                frame.verify()
            with Image.open(io.BytesIO(raw)) as frame:
                frame.load()
        except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
            raise DeviceUnavailable('screenshot_incomplete_or_corrupt') from None
        return raw

    @staticmethod
    def validate_root(root):
        if not isinstance(root,str) or not EXPORT_ROOT.fullmatch(root) or root.rsplit('/',1)[1] in ('.','..'):
            raise ValueError('invalid_export_directory')

    def exports(self, root):
        self.validate_root(root)
        names=self._shell('ls','-1',root).decode('utf-8').splitlines()
        return sorted(name for name in names if EXPORT_NAME.fullmatch(name))

    def signature(self, root, name):
        self.validate_root(root)
        if not EXPORT_NAME.fullmatch(name):
            raise ValueError('invalid_export_name')
        path=root+'/'+name
        # Only regular non-symlink project exports; never resolve links elsewhere.
        self._shell('test','!','-L',path)
        self._shell('test','-f',path)
        output=self._shell('stat','-c','%s %Y %i',path).decode().split()
        if len(output)!=3 or not all(value.isdigit() for value in output):
            raise DeviceUnavailable('export_stat_invalid')
        size=int(output[0])
        if not 0<size<=256*1024*1024:
            raise DeviceUnavailable('export_size_invalid')
        digest=self._shell('sha256sum',path,timeout=30).decode().split()
        if not digest or not re.fullmatch(r'[0-9a-f]{64}',digest[0]):
            raise DeviceUnavailable('export_digest_invalid')
        return (*map(int,output),digest[0])

    def pull(self, root, name, destination, expected):
        """Caller establishes settling first; always verify signature before AND after pull."""
        if self.signature(root,name)!=expected:
            raise DeviceUnavailable('export_changed')
        destination=Path(destination)
        if destination.exists():
            raise ValueError('private_destination_must_be_new')
        try:
            self._run('pull',root+'/'+name,str(destination),timeout=60)
            if self.signature(root,name)!=expected or destination.stat().st_size!=expected[0]:
                raise DeviceUnavailable('export_changed')
            with destination.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=expected[3]:
                    raise DeviceUnavailable('export_integrity_failed')
            destination.chmod(0o600)
        except Exception:
            destination.unlink(missing_ok=True)
            raise

    def inspect(self):
        raw=self.hierarchy()
        nodes=list(ET.fromstring(raw).iter('node'))
        labels=sum(bool(node.get('text') or node.get('content-desc')) for node in nodes)
        return {'status':'inspection_complete','package':PACKAGE,'node_count':len(nodes),
                'label_count':labels,'semantic_ui_available':labels>0,
                'automatic_export_ready':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--private-capture',type=Path,
                        help='Optional NEW private directory for raw UI/screenshot, never the repository')
    args=parser.parse_args()
    try:
        device=AqaraDevice.discover()
        result=device.inspect()
        if args.private_capture:
            repository=Path(__file__).resolve().parents[1]
            target=args.private_capture.resolve()
            if target.is_relative_to(repository):
                raise ValueError('capture_must_be_outside_repository')
            target.mkdir(mode=0o700,parents=True,exist_ok=False)
            for name,raw in [('screen.png',device.screen()),('hierarchy.xml',device.hierarchy())]:
                path=target/name;path.write_bytes(raw);path.chmod(0o600)
        print(json.dumps(result))
    except (DeviceUnavailable,ValueError):
        print(json.dumps({'status':'inspection_blocked','automatic_export_ready':False}))
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())


class RetryingDevice(AqaraDevice):
    """Bounded read retries only. Every attempt has a new dump path; no input replay."""
    def hierarchy(self, expected_package=PACKAGE):
        import time
        for attempt in range(3):
            try:
                return super().hierarchy(expected_package)
            except DeviceUnavailable as error:
                if str(error) not in ('hierarchy_unavailable','device_command_failed') or attempt==2:
                    raise
                time.sleep(.5)
