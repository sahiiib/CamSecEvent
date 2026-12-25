"""Upload authorization boundary. Provider is lazy and never created in Dry Run."""


class ArchiveService:
    def __init__(self, store, provider_factory, enabled=False):
        self.store, self.provider_factory, self.enabled = store, provider_factory, enabled

    def upload(self, device, archive_id, clip):
        plan = self.store.prepare(device, archive_id, clip)
        if not self.enabled:
            return {'status':'dry_run', 'archive_id':archive_id}
        if plan['status']=='archived':
            return {'status':'archived', 'archive_id':archive_id}
        provider = self.provider_factory()
        return dict(status='upload_authorized', **provider.grant(plan['object_key'],clip))

    def finalize(self, device, archive_id, clip):
        plan = self.store.prepare(device, archive_id, clip)
        if not self.enabled:
            return {'status':'dry_run', 'archive_id':archive_id}
        if plan['status']=='archived':
            return {'status':'archived', 'archive_id':archive_id}
        verified = self.provider_factory().verify(plan['object_key'],clip)
        return self.store.complete(device, archive_id, verified)
