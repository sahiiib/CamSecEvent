# Frankfurt PostgreSQL provisioning — 2026-12-23

The independent CamSecEvent database is provisioned. **No Function was deployed or
invoked, and no EDS or Telegram operation was performed.**

## Configuration

- PostgreSQL 17.12 in `camsecevent-postgres`, Compose project `camsecevent`.
- Official image pinned to digest
  `sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325`.
- Dedicated Docker bridge, data directory `/srv/camsecevent/postgres` and configuration
  `/etc/camsecevent/compose.yaml` on the Frankfurt host. No existing application
  networks, volumes or secrets are mounted in this container.
- Published TCP port 5433 on the host's private IPv4 address only; container port 5432.
- 1 CPU, 1 GiB memory, 128 process limit, no additional swap, rotated container logs,
  non-root PostgreSQL user, dropped capabilities and `no-new-privileges`.
- Restart policy `unless-stopped`; health check executes a local `SELECT 1`.
- TLS enabled, minimum TLS 1.2; plaintext TCP rejected. Clients must use
  `sslmode=verify-full` with the project CA. Certificate expires 2027-12-23 UTC;
  renewal must be arranged before expiry. The DNS SAN does not provision DNS.
- Dedicated admin, migration, intake and worker identities. Network access is
  limited to the two runtime identities and the project database, using SCRAM.
  Administrative access is local. Secrets remain in a root-only directory on the
  server; they are not stored in Git or this document.
- Migrations 001–003 applied only to the new database. Runtime roles have no
  superuser, role creation, database creation, DDL or DELETE privileges. Intake
  cannot update events. Worker has only the table/sequence permissions needed by
  the current queue, journal and notification implementation.
- `synchronous_commit`, `fsync` and `full_page_writes` enabled; READ COMMITTED.

## Network boundary

Created `camsecevent-fc-dry-run-sg` in the existing Frankfurt VPC, without inbound
rules or attached Functions. Do not attach the existing application's security
group to the new Functions, and reserve the new group for this project's Functions.

Two rules were added to the host's existing security group, both for TCP 5433 only:

| Priority | Action | Source |
|---|---|---|
| 1 | Allow | Dedicated CamSecEvent Function security group |
| 2 | Deny | All other IPv4 sources (`0.0.0.0/0`) |

Existing rules were preserved. No rule for the previous database's port 5432 was
added, and that database's port remains unpublished. Database HBA rules also limit
runtime access to the selected private subnet; the security group provides the
narrower project membership boundary. Local host administration is still trusted.

## Validation performed

- Verified TLS connection through the published private port using the project CA.
- Confirmed plaintext, incorrect password, incorrect server identity and remote
  administrator connections are rejected.
- Checked intake INSERT/SELECT, worker table permissions and session advisory locks.
  Test transactions were rolled back; zero events remain.
- Confirmed both runtime roles cannot DELETE or CREATE TABLE, and intake cannot UPDATE.
- Public IP port 5433 connection attempt timed out. This observation supplements the
  inspected firewall rules; it does not replace a future private FC connectivity test.
- Container healthy; original application, proxy and database start times/restart
  counts unchanged. No original application/database configuration was changed.
- Initial schema backup saved under `/srv/camsecevent/backups` with checksum.

Private evidence and a copy of the CA are retained outside Git in the owner's local
CamSecEvent deployments directory. Exact network identifiers and endpoint are in
that evidence. Application credentials and private signing keys were not copied.

## Remaining work before event processing

Deploy no Functions until the separate deployment step is authorized. Configure
both candidates in Frankfurt with the dedicated security group, private database
endpoint, CA and separate runtime credentials. Adapt FC dispatch region separately
from the Singapore EDS target region. Resolve the remaining FC invocation-role gate.

Then test connectivity from the actual Function ENIs and rejection from an unrelated
private source. Those paths have not yet been exercised. No temporary Function or
extra cloud compute resource was created for testing.

Automatic/off-host backups and certificate renewal are not configured by this step.
The initial backup resides on the same host. These operational tasks remain required
before enabling event ingestion. The new database and original application also share
the underlying host and its failure domain.
