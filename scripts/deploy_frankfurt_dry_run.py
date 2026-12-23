"""Run inside authenticated Alibaba Cloud Shell with private inputs in camsec-deploy.

Explicit stages, no EDS API calls, no event ingestion and no source activation.
Responses containing environment variables stay in private files, never stdout.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shlex
import sys
import time

REGION = 'eu-central-1'
ACCOUNT = None  # Loaded from deployment.private.json by main().
ROLE = 'CamSecEventDryRunRole'
PROJECT = None
LOGSTORE = 'function-logs'
ROOT = Path.home() / 'camsec-deploy'
FLAGS = ('EDS_STOP_ENABLED', 'EDS_UNBIND_ENABLED', 'GOGOL_TELEGRAM_SETUP_ENABLED')
ZIP_SHA = 'f4596afff5085aecd3c886e0757c7614ee032686da1097c4628aae7a821f9170'
os.umask(0o077)
DEPLOYMENT = {}

def load_private_configuration():
    global ACCOUNT, PROJECT, DEPLOYMENT
    DEPLOYMENT = json.loads((ROOT / 'deployment.private.json').read_text())
    ACCOUNT = DEPLOYMENT['account_id']
    PROJECT = DEPLOYMENT['log_project']
    required = ('account_id', 'log_project', 'database_host', 'vpc_id', 'vswitch_id', 'security_group_id')
    if any(not isinstance(DEPLOYMENT.get(k), str) or not DEPLOYMENT[k].strip() for k in required):
        raise ValueError('Private deployment fields must be nonempty strings')



def call(service, action, params=(), body=None, label=None):
    label = label or action
    command = ['aliyun', service, action, '--region', REGION, '--profile', 'camsec-frankfurt']
    if service == 'fc':
        command += ['--endpoint', 'fcv3.eu-central-1.aliyuncs.com']
    command += list(params)
    if body is not None:
        path = ROOT / (label + '.request.private.json')
        path.write_text(json.dumps(body))
        command += ['--body-file', str(path)]
    # Reuse Cloud Shell's CLI launcher. The dedicated profile contains only
    # the current Cloud Shell session's temporary STS credentials.
    alias_file = ROOT / 'aliyun-alias.private'
    if alias_file.exists():
        alias = shlex.split(shlex.split(alias_file.read_text().split('=', 1)[1])[0])
        assert len(alias) == 2 and alias[0] == '.'
        command = ['bash', '-c', 'cli_script=$1; shift; source "$cli_script" "$@"',
                   'camsec-cli', alias[1], *command[1:]]
    cli_env = dict(os.environ, ALIBABA_CLOUD_DEFAULT_REGION=REGION, ALIYUN_DEFAULT_REGION=REGION)
    completed = subprocess.run(command, capture_output=True, text=True, timeout=120, env=cli_env)
    (ROOT / (label + '.stdout.private')).write_text(completed.stdout)
    (ROOT / (label + '.stderr.private')).write_text(completed.stderr)
    if completed.returncode:
        # Never echo an SDK exception that might reproduce request credentials.
        print(json.dumps({'operation': label, 'exit_code': completed.returncode,
                          'error_file': label + '.stderr.private'}), flush=True)
        raise RuntimeError('Cloud operation failed; inspect sanitized error evidence')
    try:
        return json.loads(completed.stdout) if completed.stdout.strip() else {}
    except json.JSONDecodeError:
        return {'raw_result_file': label + '.stdout.private'}


def fc(action, name, body=None, qualifier=None, label=None, extra=()):
    args = ['--functionName', name]
    if qualifier:
        args += ['--qualifier', qualifier]
    return call('fc', action, args + list(extra), body, label or action + '-' + name)


def configuration(kind):
    env = json.loads((ROOT / (kind + '-environment.private.json')).read_text())
    assert all(env.get(k) == 'false' for k in FLAGS)
    assert env['EVENT_WORKER_REGION'] == REGION
    assert env['EVENT_WORKER_FUNCTION'] == 'gogol-event-worker-dry-run'
    assert env['EVENT_WORKER_QUALIFIER'] == 'dry-run'
    assert env['DATABASE_EXPECTED_ROLE'] == 'camsec_' + kind
    assert '@' + DEPLOYMENT['database_host'] + ':5433/camsecevent?' in env['EVENT_DATABASE_URL']
    assert 'sslmode=verify-full' in env['EVENT_DATABASE_URL']
    package = (ROOT / 'function.zip').read_bytes()
    assert hashlib.sha256(package).hexdigest() == ZIP_SHA
    return dict(functionName='gogol-event-' + kind + '-dry-run', runtime='python3.10',
                handler='database_preflight.handler', timeout=150 if kind == 'worker' else 15,
                memorySize=512, cpu=0.35, diskSize=512, instanceConcurrency=1,
                internetAccess=True, role=f'acs:ram::{ACCOUNT}:role/camseceventdryrunrole',
                environmentVariables=env, code={'zipFile': base64.b64encode(package).decode()},
                description='CamSecEvent Frankfurt dry run. No EDS actions; source disabled.',
                vpcConfig={'vpcId':DEPLOYMENT['vpc_id'],
                           'vSwitchIds':[DEPLOYMENT['vswitch_id']],
                           'securityGroupId':DEPLOYMENT['security_group_id']},
                logConfig={'project':PROJECT,'logstore':LOGSTORE,
                           'enableRequestMetrics':False,'enableInstanceMetrics':False})


def ready(name):
    for attempt in range(30):
        state = fc('GetFunction', name, label='read-' + name)
        if state.get('state') in ('Failed', 'Inactive') or state.get('lastUpdateStatus') == 'Failed':
            raise RuntimeError('Function readiness failed')
        if state.get('state') in (None, 'Active') and state.get('lastUpdateStatus') in (None, 'Successful'):
            assert all(state['environmentVariables'].get(k) == 'false' for k in FLAGS)
            return state
        time.sleep(2)
    raise RuntimeError('Function readiness timed out')


def main(stage):
    load_private_configuration()
    if stage == 'logs':
        call('sls','CreateProject',body={'projectName':PROJECT,'description':'CamSecEvent Frankfurt dry-run logs'})
        call('sls','CreateLogStore',['--project',PROJECT],
             {'logstoreName':LOGSTORE,'ttl':30,'shardCount':1,'autoSplit':False,'enableTracking':False})
        policy={'Version':'1','Statement':[{'Effect':'Allow','Action':['log:PostLogStoreLogs'],
                'Resource':f'acs:log:{REGION}:{ACCOUNT}:project/{PROJECT}/logstore/{LOGSTORE}'}]}
        call('ram','CreatePolicy',['--PolicyName','CamSecEventDryRunLogs',
             '--PolicyDocument',json.dumps(policy),'--Description','Write only CamSecEvent dry-run logs'])
        call('ram','AttachPolicyToRole',['--PolicyType','Custom','--PolicyName','CamSecEventDryRunLogs','--RoleName',ROLE])
        print('Dedicated log project, logstore and scoped role permission ready.',flush=True)
    elif stage in ('create-worker','create-intake'):
        kind=stage.split('-')[1]
        cfg=configuration(kind)
        result=call('fc','CreateFunction',body=cfg,label=stage)
        name=cfg['functionName']
        ready(name)
        fc('PutConcurrencyConfig',name,{'reservedConcurrency':2})
        print(json.dumps({'created':name,'handler':'database_preflight.handler','dry_run':True,'concurrency_cap':2}),flush=True)
    elif stage in ('probe-worker','probe-intake'):
        kind=stage.split('-')[1]; name='gogol-event-'+kind+'-dry-run'
        ready(name)
        result=fc('InvokeFunction',name,{'kind':'database_preflight'},label=stage,
                  extra=['--header','x-fc-invocation-type=Sync'])
        assert result.get('status')=='database_preflight_ok', 'Inspect private probe result'
        assert result['role']=='camsec_'+kind and result['tls'] and result['event_count']==0
        (ROOT/(stage+'.safe.json')).write_text(json.dumps(result,indent=2))
        print(json.dumps(result),flush=True)
    elif stage in ('publish-worker','publish-intake'):
        kind=stage.split('-')[1]; name='gogol-event-'+kind+'-dry-run'
        proof=json.loads((ROOT/('probe-'+kind+'.safe.json')).read_text())
        assert proof['status']=='database_preflight_ok'
        handler='worker.handler' if kind=='worker' else 'index.handler'
        fc('UpdateFunction',name,{'handler':handler})
        config=ready(name)
        assert config['handler']==handler
        version=fc('PublishFunctionVersion',name,{'description':'Dry run; TLS PostgreSQL preflight passed; no EDS tests'})
        result=fc('CreateAlias',name,{'aliasName':'dry-run','versionId':version['versionId'],
                                     'description':'Pinned dry-run release','additionalVersionWeight':{}})
        (ROOT/(kind+'-version.safe.json')).write_text(json.dumps(version,indent=2))
        print(json.dumps({'function':name,'version':version['versionId'],'alias':result}),flush=True)
    elif stage=='verify':
        for kind in ('worker','intake'):
            name='gogol-event-'+kind+'-dry-run'
            cfg=fc('GetFunction',name,qualifier='dry-run',label='final-'+kind)
            assert all(cfg['environmentVariables'].get(k)=='false' for k in FLAGS)
            assert cfg['handler']==('worker.handler' if kind=='worker' else 'index.handler')
            assert cfg['vpcConfig']['securityGroupId']==DEPLOYMENT['security_group_id']
            alias=fc('GetAlias',name,extra=['--aliasName','dry-run'])
            triggers=fc('ListTriggers',name)
            assert not triggers.get('triggers')
            cap=fc('GetConcurrencyConfig',name)
            assert cap['reservedConcurrency']==2
            safe={k:cfg.get(k) for k in ('functionName','functionArn','handler','runtime','timeout','instanceConcurrency','codeChecksum','state','vpcConfig','logConfig')}
            safe.update(alias=alias,concurrency=cap,triggers=triggers,dry_run=True)
            (ROOT/(kind+'-final.safe.json')).write_text(json.dumps(safe,indent=2))
            print(json.dumps(safe),flush=True)
    else:
        raise ValueError('Unknown deployment stage')


if __name__=='__main__':
    main(sys.argv[1])
