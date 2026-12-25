"""Offline checks; returned issue codes never contain configuration values."""
import ipaddress
from pathlib import PurePosixPath
from psycopg.conninfo import conninfo_to_dict
from ingress_security import TOKEN


def environment_issues(env, kind):
    issues=[]
    if kind not in ('intake','worker'):
        return ['invalid_function_kind']
    expected='camsec_'+kind
    if any(env.get(k) != 'false' for k in ('EDS_STOP_ENABLED','EDS_UNBIND_ENABLED','GOGOL_TELEGRAM_SETUP_ENABLED')):
        issues.append('dry_run_flags_required')
    if env.get('DATABASE_EXPECTED_ROLE') != expected:
        issues.append('database_role_required')
    try:
        db=conninfo_to_dict(env.get('EVENT_DATABASE_URL',''))
        if db.get('dbname')!='camsecevent' or db.get('user')!=expected or db.get('port')!='5433':
            issues.append('database_scope_invalid')
        if db.get('sslmode')!='verify-full' or not PurePosixPath(db.get('sslrootcert','')).is_absolute():
            issues.append('database_certificate_validation_required')
        # Require explicit private routing as well as a certificate-checked host.
        address=ipaddress.ip_address(db.get('hostaddr', db.get('host','')))
        private=any(address in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
        if not private or not db.get('host'):
            issues.append('database_private_route_required')
        if db.get('service') or db.get('sslpassword') or ',' in db.get('host',''):
            issues.append('database_indirection_not_supported')
    except Exception:
        issues.append('database_configuration_invalid')
    if (env.get('EVENT_WORKER_REGION')!='eu-central-1' or
            env.get('EVENT_WORKER_FUNCTION')!='gogol-event-worker-dry-run' or
            env.get('EVENT_WORKER_QUALIFIER')!='dry-run'):
        issues.append('private_pinned_dispatch_required')
    if kind=='intake' and TOKEN.fullmatch(env.get('CAMSEC_WEBHOOK_TOKEN','')) is None:
        issues.append('ingress_secret_required')
    if env.get('CAMSEC_WEBHOOK_PREVIOUS_TOKEN') or env.get('CAMSEC_WEBHOOK_PREVIOUS_UNTIL'):
        issues.append('rotation_window_must_be_closed_for_release')
    return sorted(set(issues))


def dry_role_issues(document, reviewed_resources=()):
    """Conservative subset checker, not a complete RAM policy simulator."""
    statements=document.get('Statement',[]) if isinstance(document,dict) else []
    if not isinstance(statements,list) or not statements:
        return ['role_policy_invalid']
    denied=False
    issues=[]
    allowed={'fc:InvokeFunction','log:PostLogStoreLogs'}
    for s in statements:
        if not isinstance(s,dict) or set(s)-{'Effect','Action','Resource'}:
            issues.append('role_policy_requires_manual_review'); continue
        actions=s.get('Action',[]); actions=[actions] if isinstance(actions,str) else actions
        resources=s.get('Resource',[]); resources=[resources] if isinstance(resources,str) else resources
        if (not isinstance(actions,list) or not actions or not all(isinstance(a,str) for a in actions) or
                not isinstance(resources,list) or not resources or not all(isinstance(r,str) for r in resources)):
            issues.append('role_policy_invalid'); continue
        if s.get('Effect')=='Deny' and ('ecd:*' in actions or '*' in actions) and '*' in resources:
            denied=True
        elif s.get('Effect')=='Allow':
            if (not set(actions)<=allowed or any('*' in r or '?' in r or not r.startswith('acs:') for r in resources)
                    or not set(resources)<=set(reviewed_resources)):
                issues.append('role_allow_too_broad')
        elif s.get('Effect')!='Deny':
            issues.append('role_policy_invalid')
    if not denied:
        issues.append('explicit_eds_deny_required')
    return sorted(set(issues))
