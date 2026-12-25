"""All ADB calls mocked. No phone interaction in the local test suite."""
from pathlib import Path
import subprocess
import tempfile
import hashlib
import sys
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'android'))
from aqara_device import AqaraDevice,DeviceUnavailable,PACKAGE


class DeviceTests(unittest.TestCase):
    def test_discovery_refuses_missing_unauthorized_and_multiple_devices(self):
        for body in ('', 'example\tunauthorized\n','one\tdevice\ntwo\tdevice\n'):
            with patch('aqara_device.subprocess.run',return_value=Mock(stdout='List of devices attached\n'+body)):
                with self.assertRaises(DeviceUnavailable): AqaraDevice.discover()

    def test_hierarchy_error_never_reads_stale_dump(self):
        device=AqaraDevice('offline-example')
        with patch.object(device,'_shell',side_effect=[b'ERROR: null root node',b'']) as call:
            with self.assertRaises(DeviceUnavailable): device.hierarchy()
            self.assertEqual(call.call_count,2)
            self.assertEqual(call.call_args_list[-1].args[:2],('rm','-f'))
            self.assertFalse(any(c.args[0]=='cat' for c in call.call_args_list))

    def test_empty_webview_is_not_automation_ready(self):
        raw=f'<hierarchy><node package="{PACKAGE}" class="android.webkit.WebView" text="" content-desc=""/></hierarchy>'.encode()
        device=AqaraDevice('offline-example')
        with patch.object(device,'hierarchy',return_value=raw):
            result=device.inspect()
        self.assertFalse(result['semantic_ui_available'])
        self.assertFalse(result['automatic_export_ready'])

    def test_foreign_app_dump_is_rejected_and_cleaned(self):
        device=AqaraDevice('offline-example')
        with patch.object(device,'_shell',side_effect=[b'UI hierchary dumped to:',b'<hierarchy><node package="another.app"/></hierarchy>',b'']):
            with self.assertRaises(DeviceUnavailable): device.hierarchy()

    def test_export_directory_and_names_cannot_escape_scope(self):
        device=AqaraDevice('offline-example')
        for root in ('/sdcard', '/sdcard/DCIM/AqaraHome/Camera/..','/sdcard/DCIM/AqaraHome/Camera/a;id'):
            with self.assertRaises(ValueError): device.exports(root)
        with patch.object(device,'_shell') as call:
            with self.assertRaises(ValueError):
                device.signature('/sdcard/DCIM/AqaraHome/Camera/example','../../other.mp4')
            call.assert_not_called()

    def test_device_timeout_is_sanitized(self):
        device=AqaraDevice('offline-example')
        with patch('aqara_device.subprocess.run',side_effect=subprocess.TimeoutExpired('private command',1)):
            with self.assertRaisesRegex(DeviceUnavailable,'device_command_failed') as error:
                device.screen()
            self.assertNotIn('private',str(error.exception))

    def test_replacement_during_pull_is_not_accepted(self):
        device=AqaraDevice('offline-example')
        expected=(3,1,1,hashlib.sha256(b'one').hexdigest())
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'clip.mp4'
            def fake_pull(*args,**kwargs):
                path.write_bytes(b'two')
            with patch.object(device,'signature',return_value=expected), patch.object(device,'_run',side_effect=fake_pull):
                with self.assertRaisesRegex(DeviceUnavailable,'export_integrity_failed'):
                    device.pull('/sdcard/DCIM/AqaraHome/Camera/example','camera_1234567890123.mp4',path,expected)
            self.assertFalse(path.exists())

    def test_successful_pull_checks_before_and_after(self):
        device=AqaraDevice('offline-example')
        expected=(3,1,1,hashlib.sha256(b'one').hexdigest())
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'clip.mp4'
            def fake_pull(*args,**kwargs):
                path.write_bytes(b'one')
            with patch.object(device,'signature',return_value=expected) as signature, patch.object(device,'_run',side_effect=fake_pull):
                device.pull('/sdcard/DCIM/AqaraHome/Camera/example','camera_1234567890123.mp4',path,expected)
                self.assertEqual(signature.call_count,2)
            self.assertEqual(path.read_bytes(),b'one')

    def test_truncated_usb_frame_is_rejected_even_with_success_exit(self):
        import io
        from PIL import Image
        out=io.BytesIO();Image.new('RGB',(4,4)).save(out,format='PNG');raw=out.getvalue()
        device=AqaraDevice('offline-example')
        for broken in (raw[:20],raw[:-10],raw[:40]+raw[-12:]):
            with patch.object(device,'_run',return_value=broken):
                with self.assertRaises(DeviceUnavailable):device.screen()

    def test_complete_png_is_preserved_byte_for_byte(self):
        import io
        from PIL import Image
        out=io.BytesIO();Image.new('RGB',(4,4)).save(out,format='PNG');raw=out.getvalue()
        with patch.object(AqaraDevice,'_run',return_value=raw):
            self.assertEqual(AqaraDevice('offline-example').screen(),raw)
