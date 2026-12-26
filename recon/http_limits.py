"""Bound request bodies before the framework parses or spools them."""
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from .ingest import MAX_BYTES

UPLOAD_LIMIT = MAX_BYTES + 1024 * 1024
JSON_LIMIT = 256 * 1024
LOGIN_LIMIT = 4096


class RequestBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        path = scope["path"]
        limit = (UPLOAD_LIMIT if path in ("/api/inspect", "/api/batches") else
                 LOGIN_LIMIT if path == "/api/auth/login" else JSON_LIMIT)
        lengths = [v for k, v in scope["headers"] if k.lower() == b"content-length"]
        if lengths:
            value = lengths[0]
            if len(lengths) != 1 or not value.isdigit() or len(value) > 12:
                return await JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)(scope, receive, send)
            if int(value) > limit:
                return await JSONResponse({"detail": "Request body too large."}, status_code=413)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, "Request body too large.")
            return message

        return await self.app(scope, limited_receive, send)
