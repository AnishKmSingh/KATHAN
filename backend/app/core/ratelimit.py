"""Limit how many sign-in / sign-up codes one internet address can request (production only).

Each email address already has its own limit. This one stops a stranger from making KATHAN send
emails to many different addresses. Counts are kept in memory, so the production server runs a
single worker process; they reset when it restarts. In development every request comes from the
same proxy address, so the limit is off.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import TooManyRequests

_HOUR = 3600
_lock = threading.Lock()
_requests: dict[str, deque[float]] = defaultdict(deque)


def limit_code_requests(request: Request) -> None:
    settings = get_settings()
    if not settings.is_production:
        return
    address = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _lock:
        for known in list(_requests):  # forget addresses that have been quiet for an hour
            while _requests[known] and _requests[known][0] <= now - _HOUR:
                _requests[known].popleft()
            if not _requests[known]:
                del _requests[known]
        if len(_requests[address]) >= settings.otp_requests_per_address_hour:
            raise TooManyRequests("Too many codes were requested from this network. Try again in an hour.")
        _requests[address].append(now)
