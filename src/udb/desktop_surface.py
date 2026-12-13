"""One reusable top-down GDI surface. Caller owns the desktop lock and visibility checks."""

from __future__ import annotations

import ctypes
from ctypes import wintypes as w

from . import _accelerate
from .computer_capture import _encode_bgrx_png
from .core import PolicyError
from .desktop_guest import BitmapHeader


class CaptureSurface:
    def __init__(self, source, width, height):
        self.size = width, height
        g = self.gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        g.CreateCompatibleDC.argtypes = [w.HDC]
        g.CreateCompatibleDC.restype = w.HDC
        g.CreateDIBSection.argtypes = [
            w.HDC,
            ctypes.c_void_p,
            w.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            w.HANDLE,
            w.DWORD,
        ]
        g.CreateDIBSection.restype = w.HBITMAP
        g.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
        g.SelectObject.restype = w.HGDIOBJ
        g.DeleteObject.argtypes = [w.HGDIOBJ]
        g.DeleteDC.argtypes = [w.HDC]
        g.StretchBlt.argtypes = [
            w.HDC,
            *([ctypes.c_int] * 4),
            w.HDC,
            *([ctypes.c_int] * 4),
            w.DWORD,
        ]
        g.SetStretchBltMode.argtypes = [w.HDC, ctypes.c_int]
        g.SetBrushOrgEx.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        g.GdiFlush.argtypes = []
        self.bitmap = self.previous = None
        self.dc = g.CreateCompatibleDC(source)
        try:
            if not self.dc:
                raise PolicyError("Windows refused the capture DC")
            length = width * height * 4
            header = BitmapHeader(
                ctypes.sizeof(BitmapHeader), width, -height, 1, 32, 0, length
            )
            ptr = ctypes.c_void_p()
            self.bitmap = g.CreateDIBSection(
                source, ctypes.byref(header), 0, ctypes.byref(ptr), None, 0
            )
            if not self.bitmap or not ptr.value:
                raise PolicyError("Windows refused the capture bitmap")
            self.previous = g.SelectObject(self.dc, self.bitmap)
            if not self.previous:
                raise PolicyError("Windows refused the capture surface")
            self.buffer = (ctypes.c_ubyte * length).from_address(ptr.value)
            encoder = getattr(_accelerate.native, "FrameEncoder", None)
            self.encoder = encoder() if encoder else None
        except BaseException:
            self.close()
            raise

    def read(self, source, box, limit, *, half=False):
        left, top, right, bottom = box
        width, height = self.size
        # BLACKONWHITE erases fine strokes on reduction. HALFTONE also
        # blurs 1:1 copies on some drivers, so use COLORONCOLOR there.
        mode = 3 if self.size == (right - left, bottom - top) else 4
        if not self.gdi.SetStretchBltMode(self.dc, mode) or (
            mode == 4 and not self.gdi.SetBrushOrgEx(self.dc, 0, 0, None)
        ):
            raise PolicyError("Windows refused the capture stretch mode")
        # On clipped displays even a successful blit may leave untouched pixels.
        # Never disclose pixels from an earlier observation.
        ctypes.memset(self.buffer, 0, ctypes.sizeof(self.buffer))
        if (
            not self.gdi.StretchBlt(
                self.dc,
                0,
                0,
                width,
                height,
                source,
                left,
                top,
                right - left,
                bottom - top,
                0x00CC0020 | 0x40000000,  # SRCCOPY | CAPTUREBLT
            )
            or not self.gdi.GdiFlush()
        ):
            raise PolicyError("Windows refused the screen capture")
        if hasattr(self.encoder, "latest"):
            return self.encoder.latest(
                memoryview(self.buffer).cast("B"),
                width // 2 if half else width,
                height // 2 if half else height,
                limit,
                half,
            )
        if self.encoder:
            return self.encoder.encode(
                memoryview(self.buffer).cast("B"), width, height, limit
            )
        return _encode_bgrx_png(self.buffer, width, height, limit)

    def close(self):
        if getattr(self, "dc", None):
            if self.previous:
                self.gdi.SelectObject(self.dc, self.previous)
            self.gdi.DeleteDC(self.dc)
            self.dc = None
            if self.bitmap:
                self.gdi.DeleteObject(self.bitmap)
            self.buffer = self.encoder = None

    def __del__(self):
        self.close()
