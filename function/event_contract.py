"""Direct camera-event contracts (no cloud access)."""

import re

FIELDS = {"schema_version", "source", "camera", "event_type", "reported_at"}


def validate_camera_event(payload):
    """Return a validated copy, or raise ValueError with a non-sensitive reason.

    reported_at is opaque IFTTT Date text, not a verified timestamp or event ID.
    """
    if not isinstance(payload, dict):
        raise ValueError("invalid_fields")
    version = payload.get('schema_version')
    if type(version) is not int or version not in (1, 2):
        raise ValueError("unsupported_schema_version")
    if set(payload) != (FIELDS if version == 1 else FIELDS | {'source_event_id'}):
        raise ValueError("invalid_fields")
    if version == 2 and (not isinstance(payload['source_event_id'], str) or
                         re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}',
                                      payload['source_event_id']) is None):
        raise ValueError('invalid_source_event_id')
    for field, expected in (
        ("source", "aqara_ifttt"),
        ("camera", "Gogol"),
        ("event_type", "unknown_face_detected"),
    ):
        if payload[field] != expected:
            raise ValueError("invalid_" + field)
    reported = payload["reported_at"]
    if (not isinstance(reported, str) or not 1 <= len(reported) <= 128
            or not reported.strip() or not reported.isprintable()
            or "{{" in reported or "}}" in reported):
        raise ValueError("invalid_reported_at")
    return dict(payload)


def unique_object(pairs):
    """Reject ambiguous JSON with repeated object member names."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_field")
        result[key] = value
    return result
