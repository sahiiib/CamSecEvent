"""Pinned scrcpy 5.2 UHID transport. Local USB only; audio/video/clipboard disabled.

Wire format: Genymobile/scrcpy v5.2 ControlMessageReader.java (Apache-2.0).
HID descriptor below describes one standard absolute touch contact, not Android
INJECT_EVENTS. No settings, root, permission grants, or EDS operations are used.
"""
import hashlib
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
from uuid import uuid4
from aqara_device import AqaraDevice, DeviceUnavailable, PACKAGE

SERVER_SHA256='24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56'
# HID Usage Tables: Digitizers/Touch Screen, Finger, Tip Switch, Contact ID,
# Generic Desktop X/Y (0..32767), Contact Count. One seven-byte input report.
TOUCH_DESCRIPTOR=bytes.fromhex(
    '050d0904a1010922a102094215002501750195018102750795018103'
    '0951750895011500257f8102050109300931150026ff7f751095028102'
    'c0050d095415002501750895018102c0')


def create_packet(identifier,name,descriptor):
    name=name.encode('utf-8')
    if not 1<=identifier<=65535 or not 1<=len(name)<=127 or not 1<=len(descriptor)<=4096:
        raise ValueError('invalid_uhid_device')
    return struct.pack('>BHHHB',12,identifier,0,0,len(name))+name+struct.pack('>H',len(descriptor))+descriptor


def input_packet(identifier,report):
    if not 1<=identifier<=65535 or not 1<=len(report)<=4096:
        raise ValueError('invalid_uhid_report')
    return struct.pack('>BHH',13,identifier,len(report))+report


def contact_report(x,y,width,height,down):
    if (type(x) is not int or type(y) is not int or type(width) is not int or type(height) is not int
            or not 1<width<=8192 or not 1<height<=8192
            or not 0<=x<width or not 0<=y<height):
        raise ValueError('invalid_touch_coordinates')
    # Contact Count counts records in the report, including a released contact.
    # Sending zero on release can defer the release until a later report.
    return struct.pack('<BBHHB',int(bool(down)),0,round(x*32767/(width-1)),
                       round(y*32767/(height-1)),1)


class UhidSession:
    def __init__(self,device,server,width=720,height=1640):
        self.device,self.server,self.width,self.height=device,Path(server),width,height
        self.socket=None;self.process=None;self.port=None;self.remote=None
        self.errors=[];self.disconnected=False

    def __enter__(self):
        if hashlib.sha256(self.server.read_bytes()).hexdigest()!=SERVER_SHA256:
            raise ValueError('unreviewed_scrcpy_server')
        token=uuid4().hex
        scid=int(token[:8],16)&0x7fffffff
        self.remote='/data/local/tmp/camsecevent-scrcpy-'+token+'.jar'
        try:
            self.device._run('push',str(self.server),self.remote,timeout=30)
            self.port=int(self.device._run('forward','tcp:0',f'localabstract:scrcpy_{scid:08x}').strip())
            command=(f'CLASSPATH={self.remote} app_process / com.genymobile.scrcpy.Server 5.2 '
                     f'scid={scid:08x} log_level=warn video=false audio=false control=true '
                     'tunnel_forward=true send_device_meta=false send_dummy_byte=true '
                     'clipboard_autosync=false cleanup=true power_on=false')
            self.process=subprocess.Popen(['adb','-s',self.device.serial,'shell',command],
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            def logs():
                for line in self.process.stdout:
                    if b'ERROR' in line or b'Exception' in line:
                        self.errors.append('scrcpy_server_error')
            threading.Thread(target=logs,daemon=True).start()
            deadline=time.monotonic()+10
            while True:
                try:
                    self.socket=socket.create_connection(('127.0.0.1',self.port),.5)
                    self.socket.settimeout(1)
                    if self.socket.recv(1)!=b'\x00':
                        raise OSError('scrcpy handshake missing')
                    break
                except OSError:
                    if self.socket:
                        self.socket.close();self.socket=None
                    if time.monotonic()>=deadline or self.process.poll() is not None:
                        raise DeviceUnavailable('scrcpy_connection_failed') from None
                    time.sleep(.1)
            self.socket.settimeout(3)
            def drain():
                try:
                    while True:
                        try:
                            if not self.socket.recv(4096):
                                self.disconnected=True;return
                        except socket.timeout: continue
                except (OSError,AttributeError): pass
            threading.Thread(target=drain,daemon=True).start()
            self.socket.sendall(create_packet(3,'CamSecEvent archive touch',TOUCH_DESCRIPTOR))
            time.sleep(.5)
            if self.errors: raise DeviceUnavailable('uhid_unavailable')
            return self
        except Exception:
            self.close();raise

    def guard(self):
        current=self.device._shell('dumpsys','activity','activities').decode()
        lines=[line for line in current.splitlines() if 'topResumedActivity=' in line or 'mResumedActivity=' in line]
        if len(lines)!=1 or PACKAGE+'/' not in lines[0]:
            raise DeviceUnavailable('aqara_not_foreground')
        if self.errors or self.disconnected or not self.process or self.process.poll() is not None:
            raise DeviceUnavailable('uhid_unavailable')

    def contact(self,x,y,down):
        self.socket.sendall(input_packet(3,contact_report(x,y,self.width,self.height,down)))

    def tap(self,x,y):
        self.guard()
        self.contact(x,y,True)
        try: time.sleep(.1)
        finally: self.contact(x,y,False)

    def swipe(self,x1,y1,x2,y2,duration=.5):
        if not .1<=duration<=2: raise ValueError('invalid_swipe_duration')
        contact_report(x1,y1,self.width,self.height,True)
        contact_report(x2,y2,self.width,self.height,False)
        self.guard()
        self.contact(x1,y1,True)
        try:
            for i in range(1,21):
                self.contact(round(x1+(x2-x1)*i/20),round(y1+(y2-y1)*i/20),True)
                time.sleep(duration/20)
        finally: self.contact(x2,y2,False)

    def close(self):
        if self.socket:
            try:
                self.socket.sendall(input_packet(3,contact_report(0,0,self.width,self.height,False)))
                self.socket.sendall(struct.pack('>BH',14,3))
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            self.socket.close();self.socket=None
        if self.process:
            try: self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try: self.process.wait(timeout=2)
                except subprocess.TimeoutExpired: self.process.kill();self.process.wait()
            self.process=None
        if self.port:
            try: self.device._run('forward','--remove',f'tcp:{self.port}')
            except DeviceUnavailable: pass
            self.port=None
        if self.remote:
            try: self.device._shell('rm','-f',self.remote)
            except DeviceUnavailable: pass
            self.remote=None

    def __exit__(self,*args): self.close()
