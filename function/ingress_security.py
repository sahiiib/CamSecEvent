"""Application-level webhook authentication. Never log headers or secrets."""
from datetime import datetime, timezone
import hmac
import os
import re

TOKEN = re.compile(r'[A-Za-z0-9_-]{32,256}')
MAX_BODY_BYTES = 16384


class IngressRejected(ValueError):
    def __init__(self, code, reason):
        self.code, self.reason = code, reason
        super().__init__(reason)


def authenticate(request, prefix="CAMSEC_WEBHOOK"):
    current = os.getenv(prefix + '_TOKEN', '')
    if TOKEN.fullmatch(current) is None:
        raise IngressRejected(503, 'ingress_not_configured')
    candidates = [current]
    previous = os.getenv(prefix + '_PREVIOUS_TOKEN', '')
    if previous:
        try:
            expiry = datetime.fromisoformat(os.environ[prefix + '_PREVIOUS_UNTIL'])
            now = datetime.now(timezone.utc)
            if TOKEN.fullmatch(previous) is None or expiry.tzinfo is None or (expiry-now).total_seconds() > 3600:
                raise ValueError()
            if expiry > now:
                candidates.append(previous)
        except (ValueError, KeyError, TypeError):
            raise IngressRejected(503, 'ingress_rotation_invalid') from None
    headers = request.get('headers', {})
    if not isinstance(headers, dict):
        raise IngressRejected(401, 'unauthorized')
    matches = [v for k, v in headers.items() if isinstance(k, str) and k.lower() == 'authorization']
    if len(matches) != 1 or not isinstance(matches[0], str):
        raise IngressRejected(401, 'unauthorized')
    value = matches[0]
    if not value.startswith('Bearer ') or TOKEN.fullmatch(value[7:]) is None:
        raise IngressRejected(401, 'unauthorized')
    # Evaluate every configured candidate; do not log which one matched.
    valid = [hmac.compare_digest(value[7:], candidate) for candidate in candidates]
    if not any(valid):
        raise IngressRejected(401, 'unauthorized')
