#!/usr/bin/env python3
"""Persistent archive spool. Default CLI is offline; Aqara export adapter is a separate gate."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.parse import urlsplit, unquote

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'function'))
from archive_contract import event_document, clip_document, timestamp, MAX_CLIP_BYTES
from event_contract import unique_object


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Retryable(Exception):
    pass


class ReviewRequired(Exception):
    pass


class HTTPSArchive:
    """Only explicit reviewed endpoint/OSS host. No URL credentials in the spool or logs."""
    def __init__(self, endpoint, token, oss_host):
        parsed = urlsplit(endpoint)
        if (parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.query or parsed.fragment
                or parsed.port not in (None,443)):
            raise ValueError('invalid_archive_endpoint')
        self.endpoint, self.token, self.oss_host = endpoint, token, oss_host
        self.opener = build_opener(NoRedirect())

    def call(self, operation, **fields):
        request = Request(self.endpoint,data=json.dumps(dict(operation=operation,**fields)).encode(),
            headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'},method='POST')
        try:
            with self.opener.open(request,timeout=30) as result:
                body = result.read(32769)
                if len(body)>32768:
                    raise ReviewRequired('response_too_large')
                return json.loads(body,object_pairs_hook=unique_object)
        except HTTPError as error:
            if error.code in (400,401,403,409):
                raise ReviewRequired('archive_request_rejected') from None
            raise Retryable('archive_unavailable') from None

    def put(self, grant, path):
        parsed = urlsplit(grant['url'])
        if (parsed.scheme!='https' or parsed.hostname!=self.oss_host or parsed.port not in (None,443)
                or parsed.username or parsed.fragment or not parsed.query
                or unquote(parsed.path) != '/'+grant['object_key']):
            raise ReviewRequired('invalid_upload_destination')
        if timestamp(grant['expires_at']).timestamp() <= time.time()+10:
            raise Retryable('upload_grant_expired')
        headers = dict(grant['headers'])
        if not isinstance(headers,dict) or any(k.lower() in ('authorization','host') for k in headers):
            raise ReviewRequired('invalid_upload_headers')
        headers['Content-Length'] = str(path.stat().st_size)
        with path.open('rb') as stream:
            request = Request(grant['url'],data=stream,headers=headers,method='PUT')
            try:
                with self.opener.open(request,timeout=60) as result:
                    if not 200<=result.status<300:
                        raise Retryable('upload_uncertain')
            except HTTPError as error:
                if error.code==409:  # An earlier PUT may have succeeded; verify existing bytes.
                    return
                raise Retryable('upload_rejected') from None


class Spool:
    def __init__(self, directory):
        self.root = Path(directory)
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        os.chmod(self.root,0o700)
        self.db = sqlite3.connect(self.root/'queue.sqlite',timeout=5)
        os.chmod(self.root/'queue.sqlite',0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS jobs(
            source_id TEXT PRIMARY KEY, document TEXT NOT NULL, created REAL NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending', archive_id TEXT, clip TEXT, path TEXT,
            attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
            error TEXT);
            CREATE TABLE IF NOT EXISTS observations(path TEXT PRIMARY KEY, signature TEXT NOT NULL, seen REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS conflicts(source_id TEXT, document TEXT, seen REAL);
            CREATE TABLE IF NOT EXISTS scan_issues(path TEXT PRIMARY KEY, code TEXT NOT NULL);
        ''')
        self.db.commit()

    def close(self):
        self.db.close()

    @contextmanager
    def exclusive(self):
        # Android/Linux advisory lock released by process death; no lease replay race.
        import fcntl
        with (self.root/'runner.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(lock,fcntl.LOCK_UN)

    def ingest(self, document, now=None):
        document = event_document(document)
        encoded = json.dumps(document,sort_keys=True)
        identity = document['source_event_id']
        with self.db:
            row = self.db.execute('SELECT document FROM jobs WHERE source_id=?',(identity,)).fetchone()
            if row and row['document']!=encoded:
                self.db.execute('INSERT INTO conflicts VALUES (?,?,?)',(identity,encoded,now or time.time()))
                self.db.execute("UPDATE jobs SET state='needs_review',error='identity_conflict' WHERE source_id=?",(identity,))
                return 'identity_conflict'
            self.db.execute('INSERT OR IGNORE INTO jobs(source_id,document,created) VALUES (?,?,?)',
                            (identity,encoded,time.time() if now is None else now))
        return 'duplicate' if row else 'accepted'

    def attach(self, identity, source, evidence, now=None, min_free=512*1024*1024):
        now = time.time() if now is None else now
        row = self.db.execute('SELECT * FROM jobs WHERE source_id=?',(identity,)).fetchone()
        if not row or row['state']=='needs_review':
            raise ReviewRequired('unknown_or_conflicting_event')
        source = Path(source)
        if source.is_symlink() or not source.is_file():
            raise ReviewRequired('invalid_export_file')
        stat = source.stat()
        signature = json.dumps([stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns])
        old = self.db.execute('SELECT * FROM observations WHERE path=?',(str(source),)).fetchone()
        if not old or old['signature']!=signature or now<old['seen']:
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO observations VALUES (?,?,?)',(str(source),signature,now))
            return 'settling'
        if now-old['seen']<6:
            return 'settling'
        if not 0<stat.st_size<=MAX_CLIP_BYTES:
            raise ReviewRequired('invalid_export_size')
        if shutil.disk_usage(self.root).free < min_free+stat.st_size:
            raise Retryable('storage_pressure')
        temp = self.root/'copy.part'
        digest, size = hashlib.sha256(),0
        try:
            with source.open('rb') as src, temp.open('wb') as dst:
                while block := src.read(1024*1024):
                    size+=len(block)
                    if size>MAX_CLIP_BYTES:
                        raise ReviewRequired('invalid_export_size')
                    digest.update(block); dst.write(block)
                dst.flush(); os.fsync(dst.fileno())
                after = os.fstat(src.fileno())
            if (stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
                raise Retryable('export_changed')
            if ((evidence.get('sha256') is not None and evidence['sha256']!=digest.hexdigest())
                    or (evidence.get('size') is not None and evidence['size']!=size)):
                raise ReviewRequired('export_integrity_failed')
            clip = clip_document(dict(evidence,sha256=digest.hexdigest(),size=size),json.loads(row['document']))
            if row['clip'] and json.loads(row['clip'])!=clip:
                raise ReviewRequired('ambiguous_export')
            name = digest.hexdigest()+'.mp4'
            temp.replace(self.root/name)
            with self.db:
                self.db.execute("UPDATE jobs SET clip=?,path=?,error=NULL WHERE source_id=?",
                                (json.dumps(clip,sort_keys=True),name,identity))
            return 'ready'
        finally:
            temp.unlink(missing_ok=True)

    def run_once(self, transport=None, now=None):
        now = time.time() if now is None else now
        row = self.db.execute("SELECT * FROM jobs WHERE state='pending' AND next_attempt<=? ORDER BY created LIMIT 1",(now,)).fetchone()
        if not row:
            return 'idle'
        if transport is None:
            return 'dry_run'  # no network, no false acknowledgement
        identity, document = row['source_id'],json.loads(row['document'])
        try:
            archive_id = row['archive_id']
            if archive_id is None:
                result = transport.call('receive',event=document)
                if result.get('disposition') not in ('accepted','duplicate'):
                    raise ReviewRequired('identity_conflict')
                archive_id = result['archive_id']
                with self.db:
                    self.db.execute('UPDATE jobs SET archive_id=? WHERE source_id=?',(archive_id,identity))
            if not document['clip_expected']:
                with self.db:
                    self.db.execute("UPDATE jobs SET state='metadata_only' WHERE source_id=?",(identity,))
                return 'metadata_only'
            if row['clip'] is None:
                with self.db:
                    self.db.execute("UPDATE jobs SET next_attempt=?,error=? WHERE source_id=?",
                        (now+30,'missing_clip' if now-row['created']>=600 else 'awaiting_export',identity))
                return 'awaiting_export'
            clip, path = json.loads(row['clip']),self.root/row['path']
            with path.open('rb') as stream:
                digest=hashlib.file_digest(stream,'sha256').hexdigest()
            if digest!=clip['sha256'] or path.stat().st_size!=clip['size']:
                raise ReviewRequired('spool_integrity_failed')
            grant = transport.call('upload',archive_id=archive_id,clip=clip)
            if grant.get('status')=='dry_run':
                with self.db:
                    self.db.execute('UPDATE jobs SET next_attempt=? WHERE source_id=?',(now+30,identity))
                return 'dry_run'
            if grant.get('status')=='archived' and grant.get('archive_id')==archive_id:
                with self.db:
                    self.db.execute("UPDATE jobs SET state='archived',error=NULL WHERE source_id=?",(identity,))
                return 'archived'
            if grant.get('status')!='upload_authorized':
                raise Retryable('upload_not_authorized')
            transport.put(grant,path)
            result = transport.call('finalize',archive_id=archive_id,clip=clip)
            if result.get('status')!='archived' or result.get('archive_id')!=archive_id:
                raise Retryable('verification_pending')
            with self.db:
                self.db.execute("UPDATE jobs SET state='archived',error=NULL WHERE source_id=?",(identity,))
            return 'archived'
        except ReviewRequired as error:
            with self.db:
                self.db.execute("UPDATE jobs SET state='needs_review',error=? WHERE source_id=?",(str(error),identity))
            return 'needs_review'
        except Exception:
            attempts=row['attempts']+1
            with self.db:
                self.db.execute('UPDATE jobs SET attempts=?,next_attempt=?,state=?,error=? WHERE source_id=?',
                    (attempts,now+min(3600,2**min(attempts,10)),
                     'needs_review' if attempts>=12 else 'pending','transfer_uncertain',identity))
            return 'retry_pending' if attempts<12 else 'needs_review'

    def status(self):
        return [dict(row) for row in self.db.execute('SELECT state,error,count(*) AS count FROM jobs GROUP BY state,error')]


def scan_inbox(spool, inbox):
    # Adapter writes manifests atomically. One malformed manifest never blocks later receipts.
    inbox = Path(inbox).resolve()
    if not inbox.is_dir():
        raise ReviewRequired('inbox_unavailable')
    for kind in ('event','clip'):
        for path in sorted(inbox.glob('*.'+kind+'.json')):
            try:
                if path.is_symlink() or path.stat().st_size>16384:
                    raise ReviewRequired('invalid_manifest_file')
                manifest=json.loads(path.read_text(),object_pairs_hook=unique_object)
                if kind=='event':
                    spool.ingest(manifest)
                else:
                    if (set(manifest)!={'file','evidence'} or not isinstance(manifest['file'],str)
                            or Path(manifest['file']).name!=manifest['file']):
                        raise ReviewRequired('invalid_export_manifest')
                    evidence=manifest['evidence']
                    spool.attach(evidence['source_event_id'],inbox/manifest['file'],evidence)
                with spool.db:
                    spool.db.execute('DELETE FROM scan_issues WHERE path=?',(str(path),))
            except Exception:
                with spool.db:
                    spool.db.execute('INSERT OR REPLACE INTO scan_issues VALUES (?,?)',
                                     (str(path),'manifest_or_export_needs_review'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spool',type=Path,required=True)
    parser.add_argument('--inbox',type=Path,required=True)
    parser.add_argument('--watch',action='store_true')
    # Deliberately no live flag in this local-stage CLI. Transport is tested by injection.
    args=parser.parse_args()
    spool=Spool(args.spool)
    try:
        with spool.exclusive():
            while True:
                try:
                    scan_inbox(spool,args.inbox)
                    result=spool.run_once()
                    print(json.dumps({'status':result,'queue':spool.status(),'scan_issues':spool.db.execute('SELECT count(*) FROM scan_issues').fetchone()[0]}),flush=True)
                except Exception:
                    print(json.dumps({'status':'scan_needs_review'}),flush=True)
                if not args.watch:
                    break
                time.sleep(5)
    finally:
        spool.close()


class ExportBridge:
    """Adapter protocol for a future device-approved event reader/exporter.

    source.page(cursor, limit) -> (event documents, next cursor)
    exporter.export(event document) -> (completed file Path, clip evidence)
    No selectors or undocumented Aqara endpoints are guessed here.
    """
    def __init__(self, spool):
        self.spool=spool
        spool.db.executescript('''CREATE TABLE IF NOT EXISTS adapter_state(
            name TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS adapter_alerts(
            code TEXT PRIMARY KEY, seen REAL NOT NULL);
        ''')

    def poll(self, source, exporter):
        db=self.spool.db
        row=db.execute("SELECT value FROM adapter_state WHERE name='cursor'").fetchone()
        try:
            events,cursor=source.page(row['value'] if row else None,100)
            if not isinstance(events,list) or len(events)>100 or not isinstance(cursor,(str,type(None))):
                raise ValueError('invalid_source_page')
            documents=[event_document(event) for event in events]
            # Each receipt commits before cursor; crash can duplicate, never skips committed page data.
            for document in documents:
                self.spool.ingest(document)
            with db:
                db.execute("INSERT OR REPLACE INTO adapter_state VALUES ('cursor',?)",(cursor,))
                db.execute("DELETE FROM adapter_alerts WHERE code='source_unavailable'")
        except Exception:
            with db:
                db.execute("INSERT OR REPLACE INTO adapter_alerts VALUES ('source_unavailable',?)",(time.time(),))
            return 'source_unavailable'
        for row in db.execute("SELECT * FROM jobs WHERE state='pending' AND clip IS NULL ORDER BY created LIMIT 20").fetchall():
            document=json.loads(row['document'])
            if not document['clip_expected']:
                continue
            try:
                path,evidence=exporter.export(document)
                self.spool.attach(row['source_id'],path,evidence)
            except Exception:
                with db:
                    db.execute("UPDATE jobs SET error='export_unavailable' WHERE source_id=?",(row['source_id'],))
        return 'polled'


if __name__=='__main__':
    main()
