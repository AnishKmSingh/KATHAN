"""A file response that stops when the person may no longer have the file."""

import time
from collections.abc import Callable
from typing import Any

from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

CHECK_SECONDS = 2


class _AccessEnded(Exception):
    pass


class GuardedFileResponse(FileResponse):
    """A player can keep one long download open for a whole video, so access is checked again while it is sent."""

    def __init__(self, allowed: Callable[[], bool], *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._allowed = allowed

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        checked = time.monotonic()

        async def guarded(message) -> None:  # noqa: ANN001
            nonlocal checked
            if message["type"] == "http.response.body" and time.monotonic() - checked >= CHECK_SECONDS:
                if not await run_in_threadpool(self._allowed):
                    raise _AccessEnded
                checked = time.monotonic()
            await send(message)

        try:
            await super().__call__(scope, receive, guarded)
        except _AccessEnded:
            return  # the server closes the unfinished connection
