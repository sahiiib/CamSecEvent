"""Check PRIVATE exported environment and role policies offline; makes no API calls.

Input: {"intake_environment": {...}, "worker_environment": {...},
        "intake_role_policy": {...}, "worker_role_policy": {...},
        "reviewed_resources": ["<independently reviewed exact resource>"]}.
Do not commit the input file. Successful linting is not proof of effective cloud IAM.
"""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'function'))
from security_checks import environment_issues, dry_role_issues


def check(data):
    issues=[]
    if not isinstance(data,dict):
        return ['snapshot_invalid']
    for kind in ('intake','worker'):
        env=data.get(kind+'_environment')
        if not isinstance(env,dict):
            issues.append(kind+':environment_missing')
        else:
            issues.extend(kind+':'+s for s in environment_issues(env,kind))
        issues.extend(kind+':'+s for s in dry_role_issues(data.get(kind+'_role_policy'), data.get('reviewed_resources', [])))
    return issues


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot',type=Path)
    args=parser.parse_args()
    try:
        issues=check(json.loads(args.snapshot.read_text()))
    except Exception:
        issues=['snapshot_invalid']
    print(json.dumps({'status':'blocked' if issues else 'offline_checks_passed','issues':issues}))
    return int(bool(issues))


if __name__=='__main__':
    sys.exit(main())
