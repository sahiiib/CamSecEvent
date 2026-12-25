"""Administrative policy publisher; never invoked by a webhook or runtime worker."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
from event_contract import unique_object
from event_store import EventStore
from target_policy import validate
from psycopg.types.json import Jsonb


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('document', type=Path, nargs='?')
    parser.add_argument('--pause', action='store_true', help='append a new revision with both actions false; never resume automatically')
    parser.add_argument('--expected-revision', type=int, required=True,
                        help='0 for first revision; otherwise current active revision')
    parser.add_argument('--reason', required=True)
    parser.add_argument('--apply', action='store_true', help='publish; otherwise offline validation only')
    args = parser.parse_args()
    if (args.document is None) == (not args.pause):
        parser.error('choose a policy document OR --pause')
    doc = None if args.pause else validate(json.loads(args.document.read_text(), object_pairs_hook=unique_object))
    if args.expected_revision < 0 or not 1 <= len(args.reason.strip()) <= 500:
        parser.error('nonnegative revision and a 1–500 character reason required')
    if not args.apply:
        print('Pause plan ready; no database connection or change.' if args.pause else
              'Valid policy; no database connection or change. Use separate administrator credentials to publish.')
        return
    # Never fall back to the runtime connection or place credentials in arguments.
    with EventStore(os.environ.get('CAMSEC_POLICY_ADMIN_DATABASE_URL', '')).connect() as conn:
        if args.pause:
            active = conn.execute('''SELECT p.revision, p.document FROM public.target_policy_active a
                JOIN public.target_policy_revisions p ON p.revision=a.revision WHERE a.singleton''').fetchone()
            if active is None or active['revision'] != args.expected_revision:
                raise ValueError('target_policy_revision_conflict')
            doc = validate(dict(active['document'], stop=False, unbind=False))
        row = conn.execute('SELECT public.publish_target_policy(%s, %s, %s) AS revision',
                           (Jsonb(doc), args.expected_revision, args.reason)).fetchone()
    print('Published policy revision', row['revision'])


if __name__ == '__main__':
    main()
