"""Optional package-local Rust kernels. Source and pure Python wheels work without Rust."""

import base64
import hashlib
import json

try:
    from . import _native as native
except ImportError:
    native = None


def base64_text(data: bytes) -> str:
    if native is not None:
        return native.base64_text(data)
    return base64.b64encode(data).decode("ascii")


def frame_digest(prefix: bytes, png_base64: str) -> str:
    if native is not None and png_base64.isascii():
        return native.frame_digest(prefix, png_base64)
    digest = hashlib.sha256(prefix)
    digest.update(png_base64.encode("ascii"))
    return digest.hexdigest()


def json_line(value, *, ascii_only=False) -> bytes:
    if native is not None:
        wire = native.json_line(value, ascii_only)
        if wire is not None:
            return wire
    text = json.dumps(value, ensure_ascii=ascii_only, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def ascii_json(value) -> str:
    if native is not None:
        wire = native.ascii_json(value)
        if wire is not None:
            return wire
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))
