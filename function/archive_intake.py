"""Separate authenticated archive API. No EDS dispatch or public object access."""
import base64
import json
import os
from event_contract import unique_object
from ingress_security import authenticate, IngressRejected, MAX_BODY_BYTES
from archive_store import ArchiveStore
from archive_service import ArchiveService


def response(code, body):
    return {'statusCode':code,'headers':{'Content-Type':'application/json','Cache-Control':'no-store'},
            'body':json.dumps(body)}


def handler(event, context):
    try:
        if isinstance(event,(str,bytes)) and len(event)>MAX_BODY_BYTES*3:
            return response(413,{'status':'request_too_large'})
        request = event if isinstance(event,dict) else json.loads(event,object_pairs_hook=unique_object)
        if request['requestContext']['http']['method'] != 'POST':
            return response(405,{'status':'post_required'})
        authenticate(request,prefix='CAMSEC_ARCHIVE')
        body = request['body']
        if not isinstance(body,(str,bytes)) or len(body)>MAX_BODY_BYTES*2:
            raise ValueError('invalid_body')
        if request.get('isBase64Encoded'):
            body = base64.b64decode(body,validate=True)
        if len(body.encode() if isinstance(body,str) else body)>MAX_BODY_BYTES:
            return response(413,{'status':'request_too_large'})
        data = json.loads(body,object_pairs_hook=unique_object)
        if not isinstance(data,dict):
            raise ValueError('invalid_request')
        operation = data.get('operation')
        fields = {'operation','event'} if operation=='receive' else {'operation','archive_id','clip'}
        if operation not in ('receive','upload','finalize') or set(data)!=fields:
            raise ValueError('invalid_operation')
        device = os.environ['ARCHIVE_DEVICE_ID']  # identity is bound to the credential, never the body
        store = ArchiveStore.from_env()
        if operation == 'receive':
            result = store.receive(device,data['event'])
            return response(409 if result['disposition']=='identity_conflict' else 202,result)
        from archive_oss import from_context
        service = ArchiveService(store,lambda:from_context(context),
                                 enabled=os.getenv('ARCHIVE_UPLOAD_ENABLED')=='true')
        result = getattr(service,operation)(device,data['archive_id'],data['clip'])
        return response(200,result)
    except IngressRejected as error:
        return response(error.code,{'status':error.reason})
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        return response(400,{'status':'invalid_archive_request'})
    except Exception:
        return response(503,{'status':'archive_unavailable'})
