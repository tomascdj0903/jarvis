"""Fenêtre Windows « à couches » : affiche une image RGBA avec sa vraie transparence (bords doux, lueur, verre).

Utilisé par l'orbe (hud.py) et l'écran de démarrage. Les pixels totalement transparents laissent passer les clics.
Ne marche que sous Windows ; ailleurs, ou en cas de souci, l'appelant garde l'ancien dessin Tk."""
import ctypes
from ctypes import wintypes

import numpy as np

GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TOOLWINDOW = -20, 0x00080000, 0x00000080
ULW_ALPHA, AC_SRC_ALPHA = 0x2, 0x1


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def premultiply(img) -> bytes:
    """RGBA (PIL) -> BGRA prémultiplié, l'ordre attendu par Windows."""
    a = np.asarray(img.convert("RGBA"), dtype=np.uint16)
    al = a[..., 3:4]
    out = np.empty(a.shape, np.uint8)
    out[..., 0] = (a[..., 2] * al[..., 0] + 127) // 255
    out[..., 1] = (a[..., 1] * al[..., 0] + 127) // 255
    out[..., 2] = (a[..., 0] * al[..., 0] + 127) // 255
    out[..., 3] = al[..., 0]
    return out.tobytes()


class Layer:
    """Une fenêtre Tk (Toplevel sans bordure) dont le contenu vient d'images RGBA. show(img) à chaque image."""

    def __init__(self, tk_window):
        u = self.u = ctypes.windll.user32
        g = self.g = ctypes.windll.gdi32
        u.GetAncestor.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.GetDC.restype = wintypes.HDC
        u.GetDC.argtypes = [wintypes.HWND]
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
                                       wintypes.HANDLE, wintypes.DWORD]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteDC.argtypes = [wintypes.HDC]
        u.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.POINTER(wintypes.SIZE),
                                          wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                          ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
        tk_window.update_idletasks()
        self.hwnd = u.GetAncestor(tk_window.winfo_id(), 2) or tk_window.winfo_id()  # GA_ROOT : la vraie fenêtre
        ex = u.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        u.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
        self.size = None
        self.dc = g.CreateCompatibleDC(None)
        self.bmp = self.old = None
        self.bits = ctypes.c_void_p()
        self.blend = BLENDFUNCTION(0, 0, 255, AC_SRC_ALPHA)

    def _alloc(self, w, h):
        if self.bmp:
            self.g.SelectObject(self.dc, self.old)
            self.g.DeleteObject(self.bmp)
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bmp = self.g.CreateDIBSection(self.dc, ctypes.byref(bi), 0, ctypes.byref(self.bits), None, 0)
        if not self.bmp:
            raise OSError("CreateDIBSection")
        self.old = self.g.SelectObject(self.dc, self.bmp)
        self.size = (w, h)

    def show(self, img):
        w, h = img.size
        if self.size != (w, h):
            self._alloc(w, h)
        data = premultiply(img)
        ctypes.memmove(self.bits, data, len(data))
        screen = self.u.GetDC(None)
        try:
            ok = self.u.UpdateLayeredWindow(self.hwnd, screen, None, ctypes.byref(wintypes.SIZE(w, h)), self.dc,
                                            ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(self.blend), ULW_ALPHA)
        finally:
            self.u.ReleaseDC(None, screen)
        if not ok:
            raise OSError(f"UpdateLayeredWindow ({ctypes.GetLastError()})")

    def close(self):
        """Libère l'image et rend une fenêtre normale (l'ancien dessin Tk peut reprendre)."""
        try:
            ex = self.u.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
            self.u.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
        except Exception:
            pass
        try:
            if self.bmp:
                self.g.SelectObject(self.dc, self.old)
                self.g.DeleteObject(self.bmp)
            self.g.DeleteDC(self.dc)
        except Exception:
            pass
        self.bmp = None
