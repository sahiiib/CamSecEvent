"""Render final reports from committed evidence. No transport or EDS calls."""
import os
from eds_processing import confirmed
from target_policy import targets_for_evidence


def destinations():
    grouped = {}
    for label, variable in (('Group', 'GOGOL_TELEGRAM_GROUP_ID'),
                            ('Owner', 'GOGOL_TELEGRAM_OWNER_ID'), ('IT', 'GOGOL_TELEGRAM_ALI_ID')):
        address = os.environ.get(variable, '').strip()
        key = address or 'missing:' + label
        grouped.setdefault(key, {'labels': [], 'address': address or None})['labels'].append(label)
    return [('/'.join(item['labels']), item['address']) for item in grouped.values()]


def clean(value, limit=100):
    return ' '.join(str(value).split())[:limit]


def render_report(row, batch_size):
    outcome = row['outcome'] or {}
    verified = row['status'] == 'succeeded' and confirmed(row['action_policy'], outcome)
    if verified:
        title = '✅ EDS state verified: stopped' + (' and unassigned.' if row['action_policy']['unbind'] else '.')
    elif row['status'] == 'dry_run':
        title = '🧪 Dry Run. No EDS changes; live state was not verified.'
    else:
        title = '⚠️ EDS success NOT confirmed. Manual review required.'
    lines = ['Gogol | ' + title, 'Event: ' + str(row['event_id']),
             'Attempt: ' + str(row['attempt_id'] or 'not started'),
             'Received: ' + row['received_at'].isoformat(),
             'Finished: ' + row['finished_at'].isoformat(),
             'Outcome: ' + clean(outcome.get('status', row['status'])),
             f'Events covered by this operation: {batch_size}.']
    if row.get('deadline_at'):
        lines.append('Deadline: ' + row['deadline_at'].isoformat() + ' (server receipt basis).')
    actions = outcome.get('actions', [])
    if not verified and any(a.get('status') == 'uncertain' for a in actions):
        lines.append('An uncertain request may have taken effect. Review state before any manual retry.')
    request_summary = ', '.join(f'{clean(action.get("kind"), 10)}={clean(action.get("status"), 12)}'
                                for action in actions[:4])
    lines.append('Requests: ' + (request_summary or 'none recorded') + '.')
    policy = row['action_policy']
    targets = targets_for_evidence(policy)
    if 'revision' in policy:
        lines.append('Policy revision: ' + clean(policy['revision'], 30) + '.')
    for target in targets:
        item = outcome.get('observations', {}).get(target, {})
        initial = outcome.get('initial_observations', {}).get(target, {})
        name = clean(item.get('name') or target or 'unconfigured target', 80)
        lines.append(f'{name}: state={clean(item.get("state") or "unknown", 30)}; '
                     f'observed={clean(item.get("observed_at") or "not observed", 40)}.')
        users = item.get('users')
        if policy.get('unbind'):
            lines.append('Assignments: ' + ('unknown' if users is None else
                         (', '.join(clean(user, 40) for user in users[:8]) or 'none')) + '.')
            before = initial.get('users')
            if isinstance(before, list) and isinstance(users, list):
                absent = sorted(set(before) - set(users))
                lines.append('Previously observed users now absent: ' +
                             (', '.join(clean(user, 40) for user in absent[:8]) or 'none') + '.')
            lines.append('Management flags: ' + clean(item.get('management_flags'), 80) + '.')
    lines.append('Full evidence and notification status are stored with the event.')
    # Plain text only, conservatively bounded even for supplementary Unicode characters.
    return '\n'.join(lines)[:1900]
