# -*- coding: utf-8 -*-
"""
Khung cửa sổ gốc của Windows cho cửa sổ Qt không viền, để dùng được:
  * Aero Snap (Win+←/→/↑/↓, kéo cửa sổ sát mép màn hình)
  * Snap Layouts của Windows 11 (hover nút phóng to -> chia 2/3/4...)
  * kéo thanh tiêu đề / nhấp đúp để phóng to theo kiểu gốc

Các hàm thuần (hit_test, inset_maximized) không phụ thuộc Windows nên test được ở mọi nền tảng.
"""
import sys
import ctypes

IS_WIN = sys.platform == "win32"

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCRBUTTONUP = 0x00A5
WM_NCMOUSELEAVE = 0x02A2

HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17

GWL_STYLE = -16
WS_CAPTION, WS_SYSMENU, WS_THICKFRAME = 0x00C00000, 0x00080000, 0x00040000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00020000, 0x00010000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20


def hit_test(x, y, w, h, border, max_rect, is_caption, resize_ok=True):
    """Mã HT* cho điểm (x, y) tính theo toạ độ logic từ góc trên-trái cửa sổ.
    max_rect: (trái, trên, phải, dưới) của nút phóng to (None = không có); is_caption: điểm nằm trên vùng kéo cửa sổ."""
    def inside(rc):
        return rc is not None and rc[0] <= x < rc[2] and rc[1] <= y < rc[3]

    if inside(max_rect) and y >= 2:                 # nút phóng to -> bật Snap Layouts của Win11
        return HTMAXBUTTON
    if resize_ok:
        left, right = x < border, x >= w - border
        top, bottom = y < border, y >= h - border
        if top and left:
            return HTTOPLEFT
        if top and right:
            return HTTOPRIGHT
        if bottom and left:
            return HTBOTTOMLEFT
        if bottom and right:
            return HTBOTTOMRIGHT
        if left:
            return HTLEFT
        if right:
            return HTRIGHT
        if top:
            return HTTOP
        if bottom:
            return HTBOTTOM
    return HTCAPTION if is_caption else HTCLIENT


def inset_maximized(rect, bx, by):
    """Khi phóng to, cửa sổ thật tràn ra ngoài màn hình đúng bằng độ dày khung -> thu vào."""
    l, t, r, b = rect
    return l + bx, t + by, r - bx, b - by


if IS_WIN:
    from ctypes import wintypes

    class _NCCALCSIZE_PARAMS(ctypes.Structure):
        _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]

    def _user32():
        u = ctypes.windll.user32
        get = getattr(u, "GetWindowLongPtrW", None) or u.GetWindowLongW
        set_ = getattr(u, "SetWindowLongPtrW", None) or u.SetWindowLongW
        get.restype, get.argtypes = ctypes.c_ssize_t, [ctypes.c_void_p, ctypes.c_int]
        set_.restype, set_.argtypes = ctypes.c_ssize_t, [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        return u, get, set_

    def enable_native_frame(hwnd):
        """Thêm kiểu cửa sổ chuẩn (khung đổi cỡ, nút phóng to/thu nhỏ, menu hệ thống)."""
        u, get, set_ = _user32()
        style = get(hwnd, GWL_STYLE)
        style |= WS_CAPTION | WS_SYSMENU | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        set_(hwnd, GWL_STYLE, style)
        u.SetWindowPos(ctypes.c_void_p(hwnd), None, 0, 0, 0, 0,
                       SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)

    def set_dark_titlebar(hwnd, dark):
        """Thanh tiêu đề gốc tối/sáng (Windows 10 1809+/11): DWMWA_USE_IMMERSIVE_DARK_MODE."""
        val = ctypes.c_int(1 if dark else 0)
        dwm = ctypes.windll.dwmapi
        for attr in (20, 19):                               # 20: Win10 2004+/Win11, 19: bản cũ
            if dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break

    def nccalcsize(lparam, maximized):
        """Xử lý WM_NCCALCSIZE (wParam=TRUE): vùng client = toàn bộ cửa sổ (không viền, không tiêu đề)."""
        if not maximized:
            return
        u = ctypes.windll.user32
        pad = u.GetSystemMetrics(92)                       # SM_CXPADDEDBORDER
        bx, by = u.GetSystemMetrics(32) + pad, u.GetSystemMetrics(33) + pad
        p = _NCCALCSIZE_PARAMS.from_address(lparam)
        r = p.rgrc[0]
        r.left, r.top, r.right, r.bottom = inset_maximized((r.left, r.top, r.right, r.bottom), bx, by)

    def window_rect(hwnd):
        rc = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
        return rc.left, rc.top, rc.right, rc.bottom


if not IS_WIN:
    def set_dark_titlebar(hwnd, dark):
        pass
