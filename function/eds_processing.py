"""EDS reconciliation with observable evidence, without notification side effects."""
from datetime import datetime, timezone
import time

from alibabacloud_ecd20200930.models import (
    DescribeDesktopsRequest, ModifyEntitlementRequest, StopDesktopsRequest,
)

POLL_SECONDS = 90
REGION = 'ap-southeast-1'


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def confirmed(policy, outcome):
    """Do not trust a status label or API request acknowledgement as evidence."""
    targets = [policy['primary']] + ([policy['secondary']] if policy['unbind'] else [])
    observations = outcome.get('observations', {})
    if (not policy['stop'] or not all(targets) or len(targets) != len(set(targets)) or
            outcome.get('verified') is not True or not isinstance(observations, dict) or
            set(observations) != set(targets)):
        return False
    for item in observations.values():
        if (not isinstance(item, dict) or not isinstance(item.get('observed_at'), str) or
                not item['observed_at'] or item.get('state') != 'Stopped'):
            return False
        if policy['unbind'] and (item.get('users') != [] or
                                not isinstance(item.get('management_flags'), list) or
                                'ASSIGNING' in item['management_flags']):
            return False
    return len({item['observed_at'] for item in observations.values()}) == 1


def reconcile(client, targets, unbind, guard, audit):
    observations, initial, actions = {}, {}, []
    results = {target: 'not_verified' for target in targets}
    attempted = set()
    deadline = time.monotonic() + POLL_SECONDS
    polls = 0

    def outcome(verified, reason):
        return dict(status=('stopped_and_unbound' if unbind else 'stopped_confirmed')
                    if verified else reason, verified=verified,
                    mode='stop_and_unbind' if unbind else 'stop_only',
                    results=results, observations=observations, initial_observations=initial,
                    actions=actions, polls=polls, completed_at=timestamp())

    while True:
        guard()
        audit('describe_requested', None, {'targets': targets})
        guard()
        try:
            reply = client.describe_desktops(DescribeDesktopsRequest(region_id=REGION, desktop_id=targets))
            desktops = reply.body.desktops or []
        except Exception as error:
            audit('describe_failed', None, {'error_type': type(error).__name__})
            return outcome(False, 'describe_failed')
        polls += 1
        # Query ALL targets on each pass: success requires one complete final read,
        # not a combination of observations from different polls.
        observed_at = timestamp()
        for target in targets:
            matching = [item for item in desktops if item.desktop_id == target]
            if len(matching) != 1:
                observations[target] = {'observed_at': observed_at, 'state': None,
                                        'users': None, 'management_flags': None}
                results[target] = 'desktop_not_verified'
            else:
                desktop = matching[0]
                users = getattr(desktop, 'end_user_ids', None)
                flags = getattr(desktop, 'management_flags', None)
                observations[target] = dict(observed_at=observed_at,
                    name=getattr(desktop, 'desktop_name', None), state=desktop.desktop_status,
                    users=sorted(users) if isinstance(users, list) else None,
                    management_flags=list(flags) if isinstance(flags, list) else None)
                item = observations[target]
                verified = item['state'] == 'Stopped' and (not unbind or
                    (item['users'] == [] and item['management_flags'] is not None and
                     'ASSIGNING' not in item['management_flags']))
                results[target] = ('stopped_and_unbound' if unbind else 'stopped_confirmed') if verified else 'unconfirmed'
            initial.setdefault(target, dict(observations[target]))
            audit('observation', target, observations[target])

        expected = 'stopped_and_unbound' if unbind else 'stopped_confirmed'
        if all(value == expected for value in results.values()):
            audit('verification_complete', None, {'verified': True, 'polls': polls})
            return outcome(True, expected)
        if any(value == 'desktop_not_verified' for value in results.values()):
            return outcome(False, 'desktop_not_verified')

        for target in targets:
            item = observations[target]
            kind = None
            if item['state'] == 'Running':
                kind = 'stop'
            elif (unbind and item['state'] == 'Stopped' and item['users'] and
                  item['management_flags'] is not None and 'ASSIGNING' not in item['management_flags']):
                kind = 'unbind'
            if kind is None or (target, kind) in attempted:
                continue
            guard()
            action = dict(kind=kind, target=target, requested_at=timestamp(), status='intent')
            if kind == 'unbind':
                action['users_before'] = list(item['users'])
            audit('action_intent', target, action)  # Durable BEFORE mutation.
            guard()
            attempted.add((target, kind))
            actions.append(action)
            try:
                if kind == 'stop':
                    reply = client.stop_desktops(StopDesktopsRequest(region_id=REGION, desktop_id=[target]))
                else:
                    reply = client.modify_entitlement(ModifyEntitlementRequest(region_id=REGION, desktop_id=target))
            except Exception as error:
                action.update(status='uncertain', error_type=type(error).__name__)
            else:
                request_id = getattr(getattr(reply, 'body', None), 'request_id', None)
                action.update(status='accepted', request_id=request_id if isinstance(request_id, str) else None)
            audit('action_result', target, action)
            # Accepted/uncertain actions are never proof of final EDS state and
            # are not retried in this attempt. A subsequent describe is required.

        if time.monotonic() >= deadline:
            return outcome(False, 'incomplete')
        time.sleep(min(4, max(0, deadline - time.monotonic())))
