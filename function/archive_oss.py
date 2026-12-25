"""OSS adapter. Construct only behind the archive upload gate; no EDS privileges."""
from datetime import datetime, timedelta, timezone
import hashlib
import re
import alibabacloud_oss_v2 as oss


class OSSArchive:
    def __init__(self, client, bucket):
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,61}[a-z0-9]',bucket):
            raise ValueError('invalid_archive_bucket')
        self.client, self.bucket = client, bucket

    def check_bucket(self):
        acl = self.client.get_bucket_acl(oss.GetBucketAclRequest(bucket=self.bucket))
        version = self.client.get_bucket_versioning(oss.GetBucketVersioningRequest(bucket=self.bucket))
        # Forbid-overwrite does not protect a versioned bucket. No fallback.
        if acl.acl != 'private' or version.version_status not in (None,''):
            raise ValueError('archive_bucket_not_safe')

    def grant(self, key, clip):
        self.check_bucket()
        request = oss.PutObjectRequest(bucket=self.bucket,key=key,content_type='video/mp4',
            content_length=clip['size'],acl='private',forbid_overwrite=True,
            server_side_encryption='AES256',metadata={'sha256':clip['sha256']})
        result = self.client.presign(request,expires=timedelta(seconds=300))
        return {'url':result.url,'headers':dict(result.signed_headers),
                'expires_at':(datetime.now(timezone.utc)+timedelta(seconds=300)).isoformat(),
                'object_key':key}

    def verify(self, key, clip):
        self.check_bucket()
        acl = self.client.get_object_acl(oss.GetObjectAclRequest(bucket=self.bucket,key=key))
        if acl.acl not in ('private','default'):
            raise ValueError('archive_object_not_private')
        result = self.client.get_object(oss.GetObjectRequest(bucket=self.bucket,key=key))
        digest, size = hashlib.sha256(), 0
        try:
            if result.content_length != clip['size'] or result.server_side_encryption != 'AES256':
                raise ValueError('archive_object_mismatch')
            while True:
                block = result.body.read(1024*1024)
                if not block:
                    break
                size += len(block)
                if size > clip['size']:
                    raise ValueError('archive_object_mismatch')
                digest.update(block)
        finally:
            result.body.close()
        if size != clip['size'] or digest.hexdigest() != clip['sha256']:
            raise ValueError('archive_object_mismatch')
        return dict(object_key=key,size=size,sha256=digest.hexdigest(),private=True)


def from_context(context):
    import os
    credential = context.credentials
    config = oss.Config(region='eu-central-1',connect_timeout=3,readwrite_timeout=15,
        retry_max_attempts=1,enabled_redirect=False,
        credentials_provider=oss.credentials.StaticCredentialsProvider(
            credential.access_key_id,credential.access_key_secret,credential.security_token))
    return OSSArchive(oss.Client(config),os.environ['ARCHIVE_OSS_BUCKET'])
