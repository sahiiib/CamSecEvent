"""Versioned target policy. No cloud calls; fail closed on configuration drift."""
from contextlib import contextmanager
import os
import re

POLICY_LOCK = 724390120033
MAX_TARGETS = 20
REGIONS = {'ap-southeast-1'}


class InvalidPolicy(ValueError):
    pass


class PolicyChanged(RuntimeError):
    pass


def validate(document):
    fields = {'schema_version', 'region', 'targets', 'stop', 'unbind'}
    if not isinstance(document, dict) or set(document) != fields:
        raise InvalidPolicy('invalid_policy_fields')
    if type(document['schema_version']) is not int or document['schema_version'] != 1:
        raise InvalidPolicy('unsupported_policy_schema')
    if not isinstance(document['region'], str) or document['region'] not in REGIONS:
        raise InvalidPolicy('unsupported_policy_region')
    targets = document['targets']
    if (not isinstance(targets, list) or not 1 <= len(targets) <= MAX_TARGETS or
            any(not isinstance(t, str) or re.fullmatch(r'ecd-[A-Za-z0-9-]{1,64}', t) is None
                for t in targets) or len(set(targets)) != len(targets)):
        raise InvalidPolicy('invalid_policy_targets')
    if any(type(document[k]) is not bool for k in ('stop', 'unbind')):
        raise InvalidPolicy('invalid_policy_actions')
    return dict(document, targets=list(targets))


def snapshot(conn):
    row = conn.execute('''SELECT p.revision, p.document FROM public.target_policy_active a
        JOIN public.target_policy_revisions p ON p.revision=a.revision WHERE a.singleton''').fetchone()
    if row is None:
        raise InvalidPolicy('missing_target_policy')
    doc = validate(row['document'])
    gates = {k: os.getenv('EDS_' + k.upper() + '_ENABLED') == 'true' for k in ('stop', 'unbind')}
    return dict(schema_version=1, revision=row['revision'], region=doc['region'],
                targets=doc['targets'], configured_actions={k: doc[k] for k in gates},
                execution_gates=gates, **{k: doc[k] and gates[k] for k in gates})


def require_current(conn, expected):
    try:
        current = snapshot(conn)
    except InvalidPolicy as error:
        raise PolicyChanged('target_policy_unavailable') from error
    if current != expected:
        raise PolicyChanged('action_policy_changed')


@contextmanager
def mutation_fence(conn, expected, work_guard):
    # Session lock, not a transaction: action intent must commit BEFORE EDS.
    # Publisher holds the corresponding exclusive transaction lock. It cannot
    # activate a revision during a mutation already admitted by this fence.
    locked = conn.execute('SELECT pg_try_advisory_lock_shared(%s) AS locked',
                          (POLICY_LOCK,)).fetchone()['locked']
    if not locked:
        raise PolicyChanged('target_policy_update_in_progress')
    try:
        require_current(conn, expected)
        work_guard()
        yield
    finally:
        conn.execute('SELECT pg_advisory_unlock_shared(%s)', (POLICY_LOCK,))


def targets_for_evidence(policy):
    # Legacy snapshots are read-only historical evidence, never executable policy.
    if 'targets' in policy:
        return policy['targets']
    return [policy.get('primary')] + ([policy.get('secondary')] if policy.get('unbind') else [])
