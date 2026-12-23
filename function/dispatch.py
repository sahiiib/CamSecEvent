"""Best-effort prompt wake-up; PostgreSQL plus the recovery timer remains authoritative."""
from io import BytesIO
import os
import re

from alibabacloud_fc20230330.client import Client
from alibabacloud_fc20230330.models import InvokeFunctionHeaders, InvokeFunctionRequest
from alibabacloud_tea_openapi.utils_models import Config
from darabonba.runtime import RuntimeOptions


def wake_worker(context):
    name = os.environ.get('EVENT_WORKER_FUNCTION', '').strip()
    qualifier = os.environ.get('EVENT_WORKER_QUALIFIER', '').strip()
    if not name or not qualifier:
        return False  # Local/default configuration; deployment requires both.
    region = os.environ.get('EVENT_WORKER_REGION', 'ap-southeast-1').strip()
    if not re.fullmatch(r'[a-z]+(?:-[a-z]+)+-[0-9]+', region):
        raise ValueError('Invalid EVENT_WORKER_REGION')
    credentials = context.credentials
    client = Client(Config(access_key_id=credentials.access_key_id,
                           access_key_secret=credentials.access_key_secret,
                           security_token=credentials.security_token,
                           region_id=region,
                           endpoint=f'fcv3.{region}.aliyuncs.com'))
    result = client.invoke_function_with_options(
        name, InvokeFunctionRequest(qualifier=qualifier, body=BytesIO(b'{"kind":"drain"}')),
        InvokeFunctionHeaders(x_fc_invocation_type='Async'),
        RuntimeOptions(connect_timeout=1000, read_timeout=1000, autoretry=False))
    return result.status_code == 202
