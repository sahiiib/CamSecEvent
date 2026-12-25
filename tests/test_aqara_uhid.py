"""Offline tests only: never starts ADB or scrcpy."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'android'))
from aqara_device import DeviceUnavailable, PACKAGE
from aqara_uhid import UhidSession, contact_report, create_packet, input_packet


class UhidTests(unittest.TestCase):
    def test_absolute_coordinates_and_release(self):
        self.assertEqual(struct.unpack('<BBHHB', contact_report(719,1639,720,1640,True)),(1,0,32767,32767,1))
        self.assertEqual(struct.unpack('<BBHHB', contact_report(0,0,720,1640,False)),(0,0,0,0,1))
        for args in [(-1,0,720,1640,True),(720,0,720,1640,True),(1,1,1,1640,True),(1.5,1,720,1640,True)]:
            with self.assertRaises(ValueError): contact_report(*args)

    def test_protocol_length_and_device_boundaries(self):
        self.assertEqual(input_packet(3,b'abc'),b'\x0d\x00\x03\x00\x03abc')
        self.assertEqual(create_packet(3,'A',b'Z'),b'\x0c\x00\x03\x00\x00\x00\x00\x01A\x00\x01Z')
        with self.assertRaises(ValueError): input_packet(0,b'a')
        with self.assertRaises(ValueError): create_packet(3,'A'*128,b'Z')

    def test_unreviewed_server_never_reaches_device(self):
        device=Mock()
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'server';path.write_bytes(b'untrusted')
            with self.assertRaisesRegex(ValueError,'unreviewed_scrcpy_server'):
                UhidSession(device,path).__enter__()
        device._run.assert_not_called()

    def test_foreign_share_sheet_blocks_input(self):
        device=Mock();device._shell.return_value=b'topResumedActivity=com.android.intentresolver/.ChooserActivity'
        session=UhidSession(device,'unused');session.socket=Mock()
        with self.assertRaisesRegex(DeviceUnavailable,'aqara_not_foreground'): session.tap(50,50)
        session.socket.sendall.assert_not_called()

    def test_disconnected_channel_blocks_input(self):
        device=Mock();device._shell.return_value=('topResumedActivity='+PACKAGE+'/AlbumActivity').encode()
        session=UhidSession(device,'unused');session.socket=Mock();session.disconnected=True
        with self.assertRaisesRegex(DeviceUnavailable,'uhid_unavailable'): session.tap(50,50)
        session.socket.sendall.assert_not_called()

    def test_invalid_swipe_does_not_press(self):
        session=UhidSession(Mock(),'unused');session.contact=Mock()
        with self.assertRaises(ValueError): session.swipe(1,1,9999,2)
        session.contact.assert_not_called()

    def test_close_removes_only_owned_resources_once(self):
        device=Mock();session=UhidSession(device,'unused');session.port=12345
        session.remote='/data/local/tmp/camsecevent-scrcpy-example.jar';session.process=Mock();session.socket=Mock()
        session.close();session.close()
        device._run.assert_called_once_with('forward','--remove','tcp:12345')
        device._shell.assert_called_once_with('rm','-f','/data/local/tmp/camsecevent-scrcpy-example.jar')
