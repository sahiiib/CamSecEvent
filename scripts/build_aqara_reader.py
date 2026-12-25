#!/usr/bin/env python3
"""Offline build using an explicitly provided, pinned official Google R8 jar."""
import argparse,hashlib,json,subprocess,tempfile,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
R8_SHA256='1b6a1ae2e088c7821256c71e1e5df7b0d0b1e4ed397bede779bfe116754895ac'

def main():
    p=argparse.ArgumentParser();p.add_argument('--r8',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if hashlib.sha256(a.r8.read_bytes()).hexdigest()!=R8_SHA256:raise ValueError('unreviewed_r8')
    destination=a.output.resolve()
    if destination.is_relative_to(ROOT):raise ValueError('build_outside_repository_required')
    destination.mkdir(mode=0o700,parents=True,exist_ok=True)
    sources=sorted((ROOT/'android/reader').glob('*.java'))
    with tempfile.TemporaryDirectory(prefix='camsec-reader-') as directory:
        work=Path(directory);classes=work/'classes';dex=work/'dex';classes.mkdir();dex.mkdir()
        stub=work/'UiAutomatorTestCase.java'
        stub.write_text('package com.android.uiautomator.testrunner; public class UiAutomatorTestCase {}')
        subprocess.run(['javac','--release','8','-Xlint:-options','-d',str(classes),str(stub),*map(str,sources)],check=True)
        subprocess.run(['java','-cp',str(a.r8),'com.android.tools.r8.D8','--min-api','26','--output',str(dex),
                        *map(str,classes.glob('*.class'))],check=True)
        jar=destination/'snapshot.jar'
        with zipfile.ZipFile(jar,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            info=zipfile.ZipInfo('classes.dex',(2020,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,(dex/'classes.dex').read_bytes())
        manifest={'sha256':hashlib.sha256(jar.read_bytes()).hexdigest(),
                  'sources':{s.name:hashlib.sha256(s.read_bytes()).hexdigest() for s in sources},'r8_sha256':R8_SHA256}
        (destination/'build.json').write_text(json.dumps(manifest,sort_keys=True)+'\n')
        jar.chmod(0o600);(destination/'build.json').chmod(0o600)
    print('reader built outside repository')

if __name__=='__main__':main()
