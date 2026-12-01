import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from random import uniform
from threading import Lock
from time import monotonic


class ProviderError(RuntimeError):
    def __init__(self, message, *, status=None, transient=False, sent=True):
        super().__init__(message)
        self.status, self.transient, self.sent = status, transient, sent


class RateLimited(ProviderError):
    def __init__(self, message, seconds=None, *, quota=False, sent=True, status=429):
        if seconds is not None:
            message += f" Try again in about {math.ceil(seconds)} seconds."
        super().__init__(message, status=status, transient=not quota, sent=sent)
        self.seconds = seconds
        self.quota = quota


_lock = Lock()
_deadlines = {}


def cooldown(scope):
    with _lock:
        remaining = _deadlines.get(scope, 0) - monotonic()
        if remaining <= 0:
            _deadlines.pop(scope, None)
        return max(0, remaining)


def defer(scope, seconds):
    with _lock:
        _deadlines[scope] = max(_deadlines.get(scope, 0), monotonic() + seconds)


def retry_after(headers, attempt=0):
    value = headers.get("retry-after")
    for candidate, divisor in ((value, 1), (headers.get("retry-after-ms"), 1000)):
        try:
            delay = float(candidate) / divisor
            if math.isfinite(delay) and delay >= 0:
                return delay
        except (TypeError, ValueError):
            pass
    if value:
        try:
            date = parsedate_to_datetime(value)
            return max(0, (date.astimezone(UTC) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
    return (0.75 * 2 ** attempt) + uniform(0.05, .4)


def quota_exhausted(response):
    if response.status_code in {402, 432, 433}:
        return True
    if response.status_code != 429:
        return False
    try:
        details = response.json().get("error", {})
        return isinstance(details, dict) and any(
            details.get(field) in ("insufficient_quota", "billing_hard_limit_reached", "quota_exceeded")
            for field in ("code", "type")
        )
    except (ValueError, AttributeError):
        return False
