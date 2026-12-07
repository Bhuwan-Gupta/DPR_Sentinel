from fastapi import HTTPException
from starlette.responses import JSONResponse

from .storage import MAX_PDF_BYTES, MAX_REVISION_PDF_BYTES


class LimitUploadBody:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        upload = (path.startswith("/api/v1/revisions/") and path.endswith("/documents")) or (
            path.startswith("/api/v1/projects/") and path.endswith("/regulatory/editions"))
        if not (scope["type"] == "http" and scope["method"] == "POST" and upload):
            await self.app(scope, receive, send)
            return
        max_bytes = MAX_REVISION_PDF_BYTES if path.endswith("/documents") else MAX_PDF_BYTES
        limit = max_bytes + 64 * 1024  # Allow for the multipart envelope.
        detail = {"code": "upload_too_large", "detail": f"The upload exceeds {max_bytes // (1024 * 1024)} MiB",
                  "resource": scope["path"]}
        content_length = dict(scope["headers"]).get(b"content-length", b"").lstrip(b"0")
        if content_length.isdigit() and (
            len(content_length) > len(str(limit)) or int(content_length) > limit
        ):
            await JSONResponse({"detail": detail}, status_code=413)(scope, receive, send)
            return

        received = 0

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, detail)
            return message

        await self.app(scope, bounded_receive, send)
