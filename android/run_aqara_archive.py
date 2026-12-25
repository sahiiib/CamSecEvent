#!/usr/bin/env python3
"""Local USB archive pilot. Inventory by default; never constructs an upload transport."""
import argparse
import json
from pathlib import Path
import re
from aqara_device import AqaraDevice,DeviceUnavailable
from aqara_snapshot import SnapshotDevice
from aqara_uhid import UhidSession
from aqara_visual import VisualNavigator
from aqara_playback import LocalOCR
from aqara_scan import Scanner,Journal
from aqara_exporter import Exporter
from archive_agent import Spool


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reader-build',type=Path,required=True);p.add_argument('--scrcpy-server',type=Path,required=True)
    p.add_argument('--ocr-root',type=Path,required=True);p.add_argument('--exports',required=True)
    p.add_argument('--private-root',type=Path,required=True);p.add_argument('--since',required=True);p.add_argument('--until',required=True)
    p.add_argument('--download',action='store_true');p.add_argument('--max-pages',type=int,default=500)
    p.add_argument('--max-events',type=int,default=5000);p.add_argument('--max-seconds',type=int,default=7200)
    args=p.parse_args();root=args.private_root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[1]):p.error('private root must be outside repository')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.stat().st_mode&0o077:p.error('private root must have mode 0700')
    AqaraDevice.validate_root(args.exports)
    spool=Spool(root/'spool')
    try:
        with spool.exclusive(),SnapshotDevice(AqaraDevice.discover().serial,args.reader_build) as device:
            package=device._shell('dumpsys','package','com.lumiunited.aqarahome.play').decode()
            if not re.search(r'\bversionName=6\.4\.8\s',package):raise DeviceUnavailable('unreviewed_aqara_version')
            with UhidSession(device,args.scrcpy_server) as touch:
                nav=VisualNavigator(device,touch,'Gogol',LocalOCR(args.ocr_root))
                exporter=Exporter(device,touch,'Gogol',args.exports,root/'captures',args.ocr_root,nav) if args.download else None
                result=Scanner(nav,Journal(spool),exporter,args.max_pages,args.max_events,args.max_seconds).run(args.since,args.until)
        print(json.dumps(result));return 0 if result['status'] in ('local_complete','inventory_complete') else 1
    except (DeviceUnavailable,ValueError,OSError):
        print(json.dumps({'status':'blocked','upload':False}));return 1
    finally:spool.close()

if __name__=='__main__':raise SystemExit(main())
