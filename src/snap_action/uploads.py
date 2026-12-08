"""Read request bodies and uploaded files, with a hard size limit."""

from collections.abc import AsyncIterator

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser


async def limited_stream(request: Request, max_bytes: int) -> AsyncIterator[bytes]:
    """Yield the request body, failing once it passes `max_bytes`."""
    too_large = HTTPException(413, f"Upload exceeds {max_bytes} bytes")

    # Fast rejection when the client declares the size up front.
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise too_large

    # The declared size can be missing or wrong, so also count the real bytes.
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > max_bytes:
            raise too_large
        yield chunk


async def read_body(request: Request, max_bytes: int) -> bytes:
    return b"".join([chunk async for chunk in limited_stream(request, max_bytes)])


async def read_first_file(request: Request, max_bytes: int) -> bytes:
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data"):
        raise HTTPException(422, "Send the image as multipart form data")

    class InMemoryParser(MultiPartParser):
        # Starlette normally spills files over 1 MB to a temp file on disk.
        spool_max_size = max_bytes

    try:
        stream = limited_stream(request, max_bytes)
        form = await InMemoryParser(request.headers, stream).parse()
    except (MultiPartException, KeyError) as exc:  # KeyError: no boundary
        raise HTTPException(400, "Malformed multipart upload") from exc

    try:
        for _, value in form.multi_items():
            if isinstance(value, UploadFile):
                return await value.read()
        raise HTTPException(422, "No file received")
    finally:
        await form.close()
