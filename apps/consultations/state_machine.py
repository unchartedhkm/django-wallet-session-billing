"""Single source of truth for session lifecycle transitions.

Each action maps the source status to the target status. Anything not listed is invalid
and raises InvalidStateTransition (HTTP 400).
"""
from apps.common.exceptions import InvalidStateTransition
from apps.consultations.models import SessionStatus as S

TRANSITIONS = {
    "assign": {S.UNASSIGNED: S.ASSIGNED},
    "accept": {S.ASSIGNED: S.ACCEPTED_BY_PROVIDER},
    "start": {S.ACCEPTED_BY_PROVIDER: S.IN_PROGRESS},
    "bill": {S.IN_PROGRESS: S.IN_PROGRESS},  # billing does not change status
    "end": {S.IN_PROGRESS: S.COMPLETED},  # user or provider ends the call
    "system_end": {S.IN_PROGRESS: S.COMPLETED},  # wallet cannot cover the next minute
    "cancel": {
        S.UNASSIGNED: S.CANCELLED,
        S.ASSIGNED: S.CANCELLED,
        S.ACCEPTED_BY_PROVIDER: S.CANCELLED,
    },
}


def next_status(current: str, action: str) -> str:
    target = TRANSITIONS.get(action, {}).get(current)
    if target is None:
        allowed_from = sorted(TRANSITIONS.get(action, {}).keys())
        allowed_text = ", ".join(allowed_from) if allowed_from else "none"
        raise InvalidStateTransition(
            f"Cannot '{action}' a session that is '{current}'. "
            f"'{action}' is only allowed from: {allowed_text}."
        )
    return target
