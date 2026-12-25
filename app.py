# -*- coding: utf-8 -*-
"""
RemoteTabs - trình remote đa tab, portable, cho Windows 11.

  * RDP : nhúng control RDP gốc của Windows (mstscax.dll, cùng lõi với mstsc.exe)
  * SSH : paramiko + bộ giả lập terminal pyte, tự vẽ bằng Qt
  * Giao diện: một hàng tab duy nhất (tab + nút "+" + thu nhỏ/phóng to/đóng),
               3 cạnh còn lại để trống.
  * Session lưu trong sessions.json cạnh file chạy (portable).
"""
import sys
import os
import json
import uuid
import base64
import ctypes
import threading
import math
import random
import argparse
from version import __version__ as APP_VERSION
import binascii
import hashlib
import re
import subprocess
from urllib.parse import quote, unquote
from collections import deque

from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtCore import QByteArray, QObject, Qt, QEvent, QPoint, QPointF, QRect, QRectF, QSize, QTimer, pyqtSignal
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QIcon,
                         QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                         QGuiApplication, QCursor, QKeySequence, QMouseEvent, QPalette)
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QStackedLayout,
    QStackedWidget, QTabBar, QToolButton, QLabel, QPushButton, QTreeWidget,
    QTreeWidgetItem, QDialog, QFormLayout, QLineEdit, QComboBox, QCheckBox,
    QDialogButtonBox, QMenu, QMessageBox, QSizePolicy, QFrame, QInputDialog,
    QAbstractItemView, QPlainTextEdit, QFileDialog, QShortcut, QColorDialog, QSpinBox)

try:
    from PyQt5.QAxContainer import QAxWidget
except Exception:  # không phải Windows / thiếu QAxContainer
    QAxWidget = None

import paramiko
import pyte

import rdp_ctrl
import rdpfile
import x11fwd
import prompt_themes
import sftp_tab
import winframe
import theme
import sshcompat

IS_WIN = sys.platform == "win32"
APP_DIR = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
           else os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(APP_DIR, "sessions.json")


def app_icon():
    """app_icon.ico: cạnh chương trình, hoặc trong gói PyInstaller (_MEIPASS). Trả về QIcon (rỗng nếu không có)."""
    for d in (APP_DIR, getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__))):
        p = os.path.join(d, "app_icon.ico") if d else ""
        if p and os.path.isfile(p):
            return QIcon(p)
    return QIcon()

# Cấu hình hiệu lực = tham số dòng lệnh (nếu có) > Cài đặt lưu trong sessions.json > mặc định
SETTING_KEYS = ("rdp_control", "rdp_dll", "xserver", "xserver_args", "x11_display",
                "term_font", "term_font_size", "prompt_theme", "rdp_fs_keys", "winscp", "editor", "open_default", "ssh_timeout", "theme", "tabbar_color", "tabc_rdp", "tabc_ssh", "tabc_sftp")
CONFIG = {k: "" for k in SETTING_KEYS}
CLI_OVERRIDES = {}
XMGR = x11fwd.XServerManager()
WINDOWS = []           # mọi cửa sổ đang mở (tab có thể tách ra cửa sổ riêng)
CLI_FILES = []           # file .rdp truyền qua dòng lệnh ("Mở bằng" / double-click)
CLI_ACTIONS = {}
CLASSIC_FRAME = False  # --classic-frame: tắt khung gốc Windows (Snap Layouts)
PROMPT_DEFAULT = "powerline"


CWD_RE = re.compile(rb"\x1b\]7;file://[^/\x07\x1b]*(?P<p>/[^\x07\x1b]*)(?:\x07|\x1b\\)")


def find_winscp(configured=""):
    """WinSCP.exe: đường dẫn trong Cài đặt, hoặc tự tìm (winscp\\ cạnh app, Program Files, LocalAppData)."""
    if configured:
        return configured if os.path.isfile(configured) else None
    cands = [os.path.join(APP_DIR, "winscp", "WinSCP.exe"), os.path.join(APP_DIR, "WinSCP.exe")]
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        b = os.environ.get(env)
        if b:
            cands += [os.path.join(b, "WinSCP", "WinSCP.exe"), os.path.join(b, "Programs", "WinSCP", "WinSCP.exe")]
    return next((c for c in cands if os.path.isfile(c)), None)


def winscp_url(s, pwd=None, cwd=""):
    """sftp://user:pass@host:port/duong/dan/ (đã mã hoá %XX) để WinSCP mở thẳng thư mục."""
    user = quote(s.get("user") or "", safe="")
    cred = user + (":" + quote(pwd, safe="") if (user and pwd) else "")
    host = str(s["host"])
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    url = f"sftp://{cred + '@' if cred else ''}{host}:{int(s['port'])}"
    if cwd:
        path = cwd if cwd.startswith("/") else "/" + cwd
        url += quote(path, safe="/~") + ("" if path.endswith("/") else "/")
    return url


def refresh_config(saved):
    for k in SETTING_KEYS:
        CONFIG[k] = (CLI_OVERRIDES.get(k) or (saved or {}).get(k) or "").strip()


# --------------------------------------------------------------------------
# Font terminal: ưu tiên font Nerd/Powerline (cho Oh My Zsh, powerlevel10k...), nạp thêm font từ fonts\
# --------------------------------------------------------------------------
NERD_FONTS = ("CaskaydiaCove Nerd Font Mono", "CaskaydiaCove NFM", "CaskaydiaMono NF",
              "MesloLGS NF", "MesloLGS Nerd Font Mono", "JetBrainsMono Nerd Font Mono",
              "JetBrainsMono NFM", "FiraCode Nerd Font Mono", "FiraCode NFM",
              "Hack Nerd Font Mono", "Hack NFM", "SauceCodePro Nerd Font Mono",
              "DejaVuSansM Nerd Font Mono", "Cascadia Code PL", "Cascadia Mono PL")
PLAIN_FONTS = ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New")
# Ký tự phân cách powerline được tự vẽ (không phụ thuộc font); E0A0 (nhánh git) thay bằng ký tự phổ thông
PL_SEPARATORS = ("", "", "", "")
PL_TEXT = {"": "⎇"}


def load_user_fonts():
    """Nạp mọi .ttf/.otf trong thư mục fonts\\ cạnh chương trình. Trả về số font nạp được."""
    d = os.path.join(APP_DIR, "fonts")
    n = 0
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.lower().endswith((".ttf", ".otf")):
                if QFontDatabase.addApplicationFont(os.path.join(d, f)) >= 0:
                    n += 1
    return n


def pick_terminal_font():
    avail = set(QFontDatabase().families())
    order = ([CONFIG["term_font"]] if CONFIG.get("term_font") else []) + list(NERD_FONTS) + list(PLAIN_FONTS)
    font = None
    for fam in order:
        if fam in avail:
            font = QFont(fam)
            break
    if font is None:
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    font.setStyleHint(QFont.Monospace)
    try:
        size = float(CONFIG.get("term_font_size") or 10.5)
        size = size if 6 <= size <= 40 else 10.5
    except ValueError:
        size = 10.5
    font.setPointSizeF(size)
    return font

DEFAULT_PORT = {"rdp": 3389, "ssh": 22}

# --------------------------------------------------------------------------
# Giao diện (màu)
# --------------------------------------------------------------------------
P = theme.with_tabbar(theme.DARK, "")
C_BAR, C_TAB, C_TAB_SEL = P["bar"], P["tab"], P["tab_sel"]
C_TEXT, C_MUTED, C_ACCENT = P["text"], P["muted"], P["accent"]
STYLE = theme.app_style(P)


TABBAR_COLOR = ""


TAB_KINDS = ("rdp", "ssh", "sftp")
TAB_KIND_COLORS = {}          # loại kết nối -> màu tab riêng (#rrggbb); thiếu = mặc định


def apply_theme(mode, tabbar=None, kinds=None):
    """Đổi giao diện sáng/tối ngay lập tức (mode: dark | light | system); tabbar: màu thanh tab (#rrggbb, rỗng = mặc định)."""
    global P, C_BAR, C_TAB, C_TAB_SEL, C_TEXT, C_MUTED, C_ACCENT, STYLE, TERM_BG, TERM_FG, SEL_BG, TABBAR_COLOR
    if tabbar is not None:
        TABBAR_COLOR = tabbar
    if kinds is not None:
        TAB_KIND_COLORS.clear()
        TAB_KIND_COLORS.update({k: v for k, v in kinds.items() if theme.valid_hex(v)})
    P = theme.with_tabbar(theme.resolve(mode), TABBAR_COLOR)
    C_BAR, C_TAB, C_TAB_SEL = P["bar"], P["tab"], P["tab_sel"]
    C_TEXT, C_MUTED, C_ACCENT = P["text"], P["muted"], P["accent"]
    STYLE = theme.app_style(P)
    ANSI.update(P["ansi"])
    TERM_BG, TERM_FG, SEL_BG = QColor(P["term_bg"]), QColor(P["term_fg"]), QColor(P["term_sel"])
    sftp_tab.set_palette(P)
    qa = QApplication.instance()
    if qa is None:
        return
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(P["tab_sel"]))
    pal.setColor(QPalette.WindowText, QColor(P["text"]))
    pal.setColor(QPalette.Base, QColor(P["input"]))
    pal.setColor(QPalette.AlternateBase, QColor(P["tab"]))
    pal.setColor(QPalette.Text, QColor(P["text"]))
    pal.setColor(QPalette.Button, QColor(P["btn"]))
    pal.setColor(QPalette.ButtonText, QColor(P["text"]))
    pal.setColor(QPalette.ToolTipBase, QColor(P["menu"]))
    pal.setColor(QPalette.ToolTipText, QColor(P["text"]))
    pal.setColor(QPalette.Highlight, QColor(P["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.PlaceholderText, QColor(P["muted"]))
    qa.setPalette(pal)
    qa.setStyleSheet(STYLE)
    for w in list(WINDOWS):
        w._restyle()
    for w in qa.topLevelWidgets():
        set_titlebar(w)


def set_titlebar(w):
    """Thanh tiêu đề gốc của Windows (hộp thoại...) theo theme tối/sáng."""
    if IS_WIN and w.isWindow() and not (w.windowFlags() & Qt.FramelessWindowHint):
        try:
            winframe.set_dark_titlebar(int(w.winId()), P["name"] == "dark")
        except Exception:
            pass


class _TitleBarFilter(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow():
            set_titlebar(obj)
        return False


# --------------------------------------------------------------------------
# Mật khẩu: mã hoá bằng Windows DPAPI (gắn với tài khoản Windows hiện tại)
# --------------------------------------------------------------------------
if IS_WIN:
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _to_blob(data):
        buf = ctypes.create_string_buffer(data, len(data))
        return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _from_blob(blob):
        out = ctypes.string_at(blob.pbData, blob.cbData)
        ctypes.windll.kernel32.LocalFree(ctypes.cast(blob.pbData, ctypes.c_void_p))
        return out

    def protect(text):
        try:
            inb, _keep = _to_blob(text.encode("utf-8"))
            outb = _BLOB()
            if not ctypes.windll.crypt32.CryptProtectData(
                    ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
                return ""
            return base64.b64encode(_from_blob(outb)).decode("ascii")
        except Exception:
            return ""

    def unprotect(token):
        try:
            inb, _keep = _to_blob(base64.b64decode(token))
            outb = _BLOB()
            if not ctypes.windll.crypt32.CryptUnprotectData(
                    ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
                return None
            return _from_blob(outb).decode("utf-8")
        except Exception:
            return None
else:
    def protect(text):      # không lưu mật khẩu ngoài Windows
        return ""

    def unprotect(token):
        return None


# --------------------------------------------------------------------------
# Đa ngôn ngữ (vi / en)
# --------------------------------------------------------------------------
LANG = "vi"
sftp_tab.set_lang_getter(lambda: LANG)
sftp_tab.set_editor_getter(lambda: CONFIG.get("editor", ""))
sshcompat.set_timeout_getter(lambda: int(CONFIG.get("ssh_timeout") or 30))
sftp_tab.set_open_getter(lambda: CONFIG.get("open_default", "") or "editor")


def set_lang(code):
    global LANG
    LANG = code if code in ("vi", "en") else "vi"


_T = {
    "home": ("Trang chủ", "Home"),
    "new_tab_tip": ("Tab mới", "New tab"),
    "close_tab": ("Đóng tab", "Close tab"),
    "add_session": ("＋  Phiên", "＋  Session"),
    "add_folder": ("＋  Thư mục", "＋  Folder"),
    "rdp_sub": ("Remote Desktop", "Remote Desktop"),
    "ssh_sub": ("Linux shell", "Linux shell"),
    "hint": ("Click một phiên để kết nối  ·  chuột phải: sửa / xoá  ·  kéo thả để sắp xếp vào thư mục",
             "Click a session to connect  ·  right-click: edit / delete  ·  drag & drop to organise into folders"),
    "empty": ("Chưa có phiên nào", "No sessions yet"),
    "m_connect": ("Kết nối", "Connect"),
    "m_edit": ("Sửa…", "Edit…"),
    "m_clear_pwd": ("Xoá mật khẩu đã lưu", "Forget saved password"),
    "m_del_session": ("Xoá phiên", "Delete session"),
    "m_rename": ("Đổi tên…", "Rename…"),
    "m_sub_folder": ("Thư mục con mới…", "New subfolder…"),
    "m_session_here": ("Thêm phiên vào đây…", "Add session here…"),
    "m_del_folder": ("Xoá thư mục", "Delete folder"),
    "m_new_folder": ("Thư mục mới…", "New folder…"),
    "m_new_session": ("Thêm phiên…", "Add session…"),
    "folder_name": ("Tên thư mục", "Folder name"),
    "new_folder": ("Thư mục mới", "New folder"),
    "confirm_del_folder": ("Xoá thư mục «{0}» và toàn bộ {1} mục bên trong?",
                           "Delete folder “{0}” and all {1} item(s) inside it?"),
    "dlg_add": ("Thêm phiên mới", "Add session"),
    "dlg_edit": ("Sửa phiên", "Edit session"),
    "f_proto": ("Giao thức", "Protocol"),
    "f_name": ("Tên gợi nhớ", "Display name"),
    "f_name_ph": ("(không bắt buộc)", "(optional)"),
    "f_host": ("IP / Host", "IP / Host"),
    "f_host_ph": ("IP hoặc tên máy", "IP address or hostname"),
    "f_port": ("Port", "Port"),
    "f_user": ("Username", "Username"),
    "f_key": ("Private key", "Private key"),
    "f_key_ph": ("(tuỳ chọn) file private key OpenSSH/PEM — để trống: dùng mật khẩu", "(optional) OpenSSH/PEM private key file — empty: use password"),
    "pwd_key": ("Passphrase của private key", "Private key passphrase"),
    "f_folder": ("Thư mục", "Folder"),
    "f_root": ("(Gốc — không thư mục)", "(Root — no folder)"),
    "p_rdp": ("RDP (Windows Remote Desktop)", "RDP (Windows Remote Desktop)"),
    "p_ssh": ("SSH (Linux shell)", "SSH (Linux shell)"),
    "login": ("Đăng nhập", "Sign in"),
    "pwd_ssh": ("Mật khẩu (để trống nếu dùng SSH key)", "Password (leave empty to use an SSH key)"),
    "pwd_rdp": ("Mật khẩu (để trống: Windows sẽ hỏi)", "Password (leave empty: Windows will ask)"),
    "save_pwd": ("Lưu mật khẩu (mã hoá DPAPI, chỉ giải mã được bởi tài khoản Windows này)",
                 "Remember password (DPAPI-encrypted, only this Windows account can decrypt it)"),
    "ssh_connecting": ("Đang kết nối {0} …", "Connecting to {0} …"),
    "ssh_connected": ("Đã kết nối.", "Connected."),
    "ssh_error": ("Lỗi: {0}", "Error: {0}"),
    "ssh_ended": ("[Đã ngắt kết nối — nhấn Enter để kết nối lại, hoặc đóng tab]",
                  "[Disconnected — press Enter to reconnect, or close the tab]"),
    "rdp_reconnect": ("Kết nối lại", "Reconnect"),
    "rdp_win_only": ("RDP chỉ chạy trên Windows (cần PyQt5 + QAxContainer).",
                     "RDP only works on Windows (needs PyQt5 + QAxContainer)."),
    "rdp_no_ctrl": ("Không tạo được control RDP (mstscax.dll). Xem báo cáo chẩn đoán bên dưới; "
                    "có thể chỉnh CLSID / đường dẫn DLL trong Cài đặt (nút bánh răng ở Trang chủ) rồi bấm Thử lại.",
                    "Could not create the RDP control (mstscax.dll). See the diagnostic report below; you can adjust the "
                    "CLSID / DLL path in Settings (gear button on Home) and press Retry."),
    "rdp_disc": ("Đã ngắt kết nối khỏi <b>{0}</b>.", "Disconnected from <b>{0}</b>."),
    "save_fail": ("Không ghi được {0}\n{1}", "Could not write {0}\n{1}"),
    "lang_vi": ("Tiếng Việt", "Vietnamese"),
    "lang_en": ("Tiếng Anh", "English"),
    "settings": ("Cài đặt", "Settings"),
    "browse": ("Chọn…", "Browse…"),
    "copy": ("Sao chép", "Copy"),
    "retry": ("Thử lại", "Retry"),
    "rdp_diag": ("Chẩn đoán RDP", "Diagnose RDP"),
    "rdp_diag_ok": ("Tạo được control RDP.", "RDP control created successfully."),
    "set_group_rdp": ("RDP", "RDP"),
    "set_group_x11": ("X11 (SSH)", "X11 (SSH)"),
    "set_group_term": ("Terminal SSH (Oh My Zsh, powerlevel10k…)", "SSH terminal (Oh My Zsh, powerlevel10k…)"),
    "set_term_font": ("Font terminal", "Terminal font"),
    "set_term_font_ph": ("(để trống: tự chọn Nerd Font nếu có, rồi Cascadia/Consolas)",
                         "(empty: auto-pick a Nerd Font if present, then Cascadia/Consolas)"),
    "set_term_size": ("Cỡ chữ (pt)", "Font size (pt)"),
    "set_term_size_ph": ("(mặc định 10.5; áp dụng cho tab mới)", "(default 10.5; applies to new tabs)"),
    "set_rdp_control": ("Control RDP (CLSID hoặc ProgID)", "RDP control (CLSID or ProgID)"),
    "set_rdp_control_ph": ("(để trống: tự thử CLSID từ mới đến cũ)", "(empty: auto-try CLSIDs, newest first)"),
    "set_rdp_dll": ("Đường dẫn mstscax.dll", "Path to mstscax.dll"),
    "set_rdp_dll_ph": ("(để trống: dùng DLL đã đăng ký sẵn trong Windows)", "(empty: use the DLL already registered in Windows)"),
    "set_xserver": ("X server (Xming / VcXsrv)", "X server (Xming / VcXsrv)"),
    "set_xserver_ph": ("(để trống: tự tìm trong thư mục x11\\ cạnh chương trình)", "(empty: auto-detect in the x11\\ folder next to the app)"),
    "set_xargs": ("Tham số X server", "X server arguments"),
    "set_xargs_ph": ("(để trống: mặc định; dùng {display} và {auth})", "(empty: default; placeholders {display} and {auth})"),
    "set_xdisplay": ("Dùng X server đã chạy sẵn", "Use an already-running X server"),
    "set_xdisplay_ph": ("(ví dụ 127.0.0.1:0 — để trống: tự khởi chạy)", "(e.g. 127.0.0.1:0 — empty: start one automatically)"),
    "set_note": ("Tham số dòng lệnh (--rdp-dll, --rdp-control, --xserver, --xserver-args, --x11-display, --data) "
                 "được ưu tiên hơn các giá trị này.",
                 "Command-line options (--rdp-dll, --rdp-control, --xserver, --xserver-args, --x11-display, --data) "
                 "take precedence over these values."),
    "x11_btn_start": ("Bật X11 server (thủ công)", "Start X11 server (manual)"),
    "x11_btn_stop": ("Tắt X11 server ({0}) - các ứng dụng đồ hoạ đang mở sẽ đóng", "Stop X11 server ({0}) - open GUI apps will close"),
    "x11_btn_ext": ("Đang dùng X server ngoài ({0}) - ứng dụng không quản lý", "Using an external X server ({0}) - not managed by the app"),
    "x11_died": ("X server đã tự thoát (mã {0}) sau {1} giây.\nNhật ký: {2}", "The X server exited by itself (code {0}) after {1} s.\nLog: {2}"),
    "x11_starting": ("Đang bật X11 server...", "Starting X11 server..."),
    "x11_fail": ("Không bật được X server:\n{0}", "Could not start the X server:\n{0}"),
    "ssh_x11_off": ("X11: X server chưa bật nên phiên này không có $DISPLAY. Bấm nút X11 ở Trang chủ rồi mở lại phiên (đóng tab, kết nối lại) nếu cần chạy ứng dụng đồ hoạ.",
                    "X11: the X server is not running, so this session has no $DISPLAY. Press the X11 button on Home, then reconnect (close the tab and open the session again) if you need GUI apps."),
    "x11_run_unreach": ("X11: ứng dụng đã kết nối nhưng không tới được X server cục bộ ({0}). X server còn chạy không?",
                        "X11: the app connected but the local X server is unreachable ({0}). Is it still running?"),
    "x11_ck_none": ("trống", "an empty"), "x11_ck_other": ("khác", "a different"),
    "x11_run_cookie": ("X11: ứng dụng gửi cookie {0} không khớp với phiên này (có thể ~/.Xauthority trên server còn bản ghi cũ).",
                       "X11: the app sent {0} cookie that does not match this session (stale ~/.Xauthority entry on the server?)."),
    "x11_run_refused": ("X11: X server từ chối kết nối{0}.", "X11: the X server refused the connection{0}."),
    "f_prompt": ("Prompt shell", "Shell prompt"),
    "prompt_follow": ("Theo cài đặt chung", "Use global setting"),
    "prompt_off": ("Tắt (giữ prompt của server)", "Off (keep the server's prompt)"),
    "prompt_powerline": ("Powerline (giống agnoster của Oh My Zsh)", "Powerline (agnoster-like, as in Oh My Zsh)"),
    "prompt_clean": ("Clean (2 dòng, ❯ đổi màu theo kết quả lệnh)", "Clean (2 lines, ❯ colour follows exit status)"),
    "set_fs_keys": ("Phím Windows (Alt+Tab...) trong RDP khi toàn màn hình", "Windows keys (Alt+Tab…) in RDP when full screen"),
    "fs_keys_remote": ("Gửi sang máy từ xa (như mstsc)", "Send to the remote computer (like mstsc)"),
    "fs_keys_local": ("Giữ ở máy này", "Keep on this computer"),
    "open_rdp_file": ("Mở file .rdp…", "Open .rdp file…"),
    "open_rdp_tip": ("Mở file .rdp (CyberArk, mstsc...). Cũng có thể kéo thả file .rdp vào cửa sổ hoặc dùng 'Mở bằng'.",
                     "Open an .rdp file (CyberArk, mstsc...). You can also drop a .rdp file on the window or use 'Open with'."),
    "rdp_file_filter": ("File RDP (*.rdp);;Tất cả (*.*)", "RDP files (*.rdp);;All files (*.*)"),
    "rdp_file_bad": ("Không đọc được file .rdp:\n{0}\n\n{1}", "Could not read the .rdp file:\n{0}\n\n{1}"),
    "rdp_file_nohost": ("File .rdp không có dòng 'full address'.", "The .rdp file has no 'full address' line."),
    "reg_rdp": ("Đăng ký 'Mở bằng' cho .rdp", "Register 'Open with' for .rdp"),
    "unreg_rdp": ("Gỡ đăng ký", "Unregister"),
    "reg_rdp_ok": ("Đã đăng ký. Chuột phải file .rdp → Mở bằng → Chọn ứng dụng khác → RemoteTabs (có thể tick 'Luôn dùng').",
                   "Registered. Right-click a .rdp file → Open with → Choose another app → RemoteTabs (optionally tick 'Always')."),
    "unreg_rdp_ok": ("Đã gỡ đăng ký.", "Unregistered."),
    "reg_rdp_dev": ("Chỉ dùng được với bản RemoteTabs.exe đã đóng gói (build.bat).", "Only available in the packaged RemoteTabs.exe (build.bat)."),
    "set_group_winscp": ("WinSCP", "WinSCP"),
    "set_winscp": ("Đường dẫn WinSCP.exe", "Path to WinSCP.exe"),
    "set_open": ("Mở file (nhấp đúp) trên SFTP/FTP bằng", "Open files (double-click) on SFTP/FTP with"),
    "open_editor": ("Trình soạn thảo (không chạy file)", "Text editor (never executes the file)"),
    "open_system": ("Chương trình mặc định của Windows", "Windows default program"),
    "set_timeout": ("Thời gian chờ kết nối SSH/SFTP", "SSH/SFTP connect timeout"),
    "set_editor": ("Trình soạn thảo cho “Sửa” (SFTP/FTP)", "Editor for “Edit” (SFTP/FTP)"),
    "set_editor_ph": ("(để trống: tự tìm Notepad++, không có thì dùng Notepad)", "(empty: auto-detect Notepad++, else Notepad)"),
    "set_winscp_ph": ("(để trống: tự tìm trong winscp\\ cạnh chương trình hoặc Program Files)", "(empty: auto-detect in winscp\\ next to the app or Program Files)"),
    "f_kind": ("Kiểu kết nối", "Connection type"),
    "kind_ssh": ("SSH (terminal)", "SSH (terminal)"),
    "kind_ftp": ("FTP (mở tab FTP)", "FTP (opens an FTP tab)"),
    "kind_ftps": ("FTPS - FTP qua TLS (mở tab FTP)", "FTPS - FTP over TLS (opens an FTP tab)"),
    "ftp_anon": ("Để trống tên người dùng để đăng nhập ẩn danh (anonymous).", "Leave the user empty for anonymous login."),
    "m_sftp": ("Kết nối SFTP", "Connect via SFTP"),
    "sftp_here": ("Mở thư mục hiện tại trong tab mới (SFTP)", "Open the current folder in a new tab (SFTP)"),
    "winscp_open": ("Mở thư mục hiện tại trong WinSCP", "Open the current folder in WinSCP"),
    "winscp_missing": ("Chưa tìm thấy WinSCP.exe.\nĐặt đường dẫn trong Cài đặt → WinSCP.", "WinSCP.exe not found.\nSet its path in Settings → WinSCP."),
    "cwd_unknown": ("Không xác định được thư mục hiện tại của terminal (terminal đang chạy chương trình, đang gõ dở lệnh, hoặc prompt không kết thúc bằng $ # % >). Đã mở ở thư mục gốc của user.\n\nĐể luôn đúng: chọn kiểu prompt ‘Giữ prompt cũ, chỉ theo dõi thư mục hiện tại’ trong phiên.", "Could not determine the terminal's current directory (a program is running, a command is half typed, or the prompt does not end with $ # % >). Opened at the user's home.\n\nTo always get it right, choose the ‘Keep the server's prompt, only track the current directory’ prompt option for this session."),
    "winscp_fail": ("Không chạy được WinSCP:\n{0}", "Could not start WinSCP:\n{0}"),
    "prompt_cwd": ("Giữ prompt cũ, chỉ theo dõi thư mục hiện tại (cho WinSCP)", "Keep the server's prompt, only track the current folder (for WinSCP)"),
    "set_group_ui": ("Giao diện", "Appearance"),
    "set_tabbar": ("Màu thanh tab", "Tab bar colour"),
    "set_tabcolors": ("Màu tab theo loại kết nối", "Tab colour by connection type"),
    "tabk_rdp": ("Tab RDP", "RDP tabs"),
    "tabk_ssh": ("Tab SSH", "SSH tabs"),
    "tabk_sftp": ("Tab SFTP / FTP", "SFTP / FTP tabs"),
    "tabk_reset": ("Mặc định", "Default"),
    "tabbar_default": ("Mặc định (theo giao diện)", "Default (follow theme)"),
    "tabbar_custom": ("Chọn màu khác…", "Custom colour…"),
    "set_theme": ("Chế độ màu", "Colour mode"),
    "theme_dark": ("Tối", "Dark"),
    "theme_light": ("Sáng", "Light"),
    "theme_system": ("Theo Windows", "Follow Windows"),
    "set_prompt": ("Prompt đẹp cho bash", "Pretty bash prompt"),
    "win_full": ("Toàn màn hình (F11)", "Full screen (F11)"),
    "win_full_exit": ("Thoát toàn màn hình (F11)", "Exit full screen (F11)"),
    "win_snap": ("Chia màn hình", "Snap layouts"),
    "win_detach": ("Tách tab ra cửa sổ riêng", "Move tab to a new window"),
    "win_moveto": ("Chuyển tab sang cửa sổ khác", "Move tab to another window"),
    "win_n": ("Cửa sổ {0}", "Window {0}"),
    "snap_max": ("Phóng to", "Maximize"),
    "snap_left": ("Nửa trái", "Left half"), "snap_right": ("Nửa phải", "Right half"),
    "snap_top": ("Nửa trên", "Top half"), "snap_bottom": ("Nửa dưới", "Bottom half"),
    "snap_tl": ("1/4 trên-trái", "Top-left quarter"), "snap_tr": ("1/4 trên-phải", "Top-right quarter"),
    "snap_bl": ("1/4 dưới-trái", "Bottom-left quarter"), "snap_br": ("1/4 dưới-phải", "Bottom-right quarter"),
    "snap_l3": ("1/3 trái", "Left third"), "snap_c3": ("1/3 giữa", "Middle third"), "snap_r3": ("1/3 phải", "Right third"),
    "snap_l23": ("2/3 trái", "Left two-thirds"), "snap_r23": ("2/3 phải", "Right two-thirds"),
    "f_x11": ("Chuyển tiếp X11 (chạy ứng dụng đồ hoạ Linux)", "X11 forwarding (run Linux GUI apps)"),
    "ssh_x11_started": ("X11: đã chạy X server ({0}) tại {1}.", "X11: started X server ({0}) at {1}."),
    "ssh_x11_on": ("X11: đã bật chuyển tiếp ({0}).", "X11: forwarding enabled ({0})."),
    "ssh_x11_refused": ("X11: server từ chối (cần 'X11Forwarding yes' trong sshd_config và gói xauth). Vẫn mở shell thường.",
                        "X11: refused by server (needs 'X11Forwarding yes' in sshd_config and the xauth package). Opening a plain shell."),
    "ssh_x11_noserver": ("Không tìm thấy X server. Đặt VcXsrv/Xming vào thư mục x11\\ hoặc chỉ đường dẫn trong Cài đặt.",
                         "No X server found. Put VcXsrv/Xming in the x11\\ folder or set its path in Settings."),
    "ssh_x11_badpath": ("Không thấy file X server: {0}", "X server file not found: {0}"),
    "ssh_x11_unreach": ("X11: không kết nối được X server tại {0}.", "X11: cannot reach the X server at {0}."),
    "ssh_x11_startfail": ("Không khởi động được X server ({0}).", "Could not start the X server ({0})."),
}


def tr(key, *args):
    s = _T[key][0 if LANG == "vi" else 1]
    return s.format(*args) if args else s


# --------------------------------------------------------------------------
# Icon vẽ bằng code (Windows không hiển thị emoji cờ nên tự vẽ cờ)
# --------------------------------------------------------------------------
def _pixmap(w, h):
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    return pm


def flag_icon(code, w=30, h=20):
    pm = _pixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 3, 3)
    p.setClipPath(clip)
    if code == "vi":
        p.fillRect(QRectF(0, 0, w, h), QColor("#da251d"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffff00"))
        pts = []
        R, r = h * 0.32, h * 0.32 * 0.382
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = R if i % 2 == 0 else r
            pts.append(QPointF(w / 2 + rad * math.cos(ang), h / 2 + 0.5 + rad * math.sin(ang)))
        p.drawPolygon(QPolygonF(pts))
    else:   # cờ Anh (Union Jack)
        p.fillRect(QRectF(0, 0, w, h), QColor("#012169"))
        p.setPen(QPen(QColor("white"), h * 0.22))
        p.drawLine(0, 0, w, h)
        p.drawLine(0, h, w, 0)
        p.setPen(QPen(QColor("#c8102e"), h * 0.09))
        p.drawLine(0, 0, w, h)
        p.drawLine(0, h, w, 0)
        p.fillRect(QRectF(0, h * 0.5 - h * 0.17, w, h * 0.34), QColor("white"))
        p.fillRect(QRectF(w * 0.5 - h * 0.17, 0, h * 0.34, h), QColor("white"))
        p.fillRect(QRectF(0, h * 0.5 - h * 0.1, w, h * 0.2), QColor("#c8102e"))
        p.fillRect(QRectF(w * 0.5 - h * 0.1, 0, h * 0.2, h), QColor("#c8102e"))
    p.end()
    return QIcon(pm)


def folder_icon(color):
    w, h = 20, 16
    pm = _pixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    dark = QColor(color).darker(125)
    p.setBrush(dark)
    p.drawRoundedRect(QRectF(1, 1.5, 8, 5), 1.6, 1.6)          # tai thư mục
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(1, 4, w - 2, h - 5.5), 2.2, 2.2)  # thân
    p.end()
    return QIcon(pm)


def dot_icon(color):
    w, h = 20, 16
    pm = _pixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(w / 2, h / 2), 3.6, 3.6)
    p.end()
    return QIcon(pm)


# --------------------------------------------------------------------------
# Lưu trữ session + cây thư mục
# --------------------------------------------------------------------------
# Bảng màu ngẫu nhiên cho thư mục. Thư mục anh/em kề nhau không bao giờ trùng màu.
PALETTE = ["#ef5350", "#ff9800", "#fbc02d", "#9ccc65", "#26a69a",
           "#26c6da", "#42a5f5", "#7986cb", "#ab47bc", "#ec407a"]


class SessionStore:
    def __init__(self, path=DATA_FILE):
        self.path = path
        self.items = []       # phiên: id, proto, name, host, port, user, pwd, folder
        self.folders = []     # thư mục: id, proto, name, parent, color, expanded
        self.lang = "vi"
        self.settings = {}    # cài đặt: rdp_control, rdp_dll, xserver, xserver_args, x11_display
        self.load()

    # ---- đọc / ghi ------------------------------------------------------
    def load(self):
        items, folders, lang, settings = [], [], "vi", {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):                 # định dạng cũ (v1)
                items = data
            elif isinstance(data, dict):
                items = data.get("sessions", [])
                folders = data.get("folders", [])
                lang = data.get("lang", "vi")
                settings = data.get("settings", {})
        except Exception:
            pass
        self.settings = ({k: str(v) for k, v in settings.items() if k in SETTING_KEYS}
                         if isinstance(settings, dict) else {})
        self.items = [d for d in items if isinstance(d, dict) and "host" in d]
        self.folders = [d for d in folders if isinstance(d, dict) and "id" in d]
        self.lang = lang if lang in ("vi", "en") else "vi"
        ids = {f["id"] for f in self.folders}
        for f in self.folders:
            f.setdefault("name", "?")
            f.setdefault("proto", "ssh")
            f.setdefault("expanded", True)
            if f.get("parent") not in ids or f.get("parent") == f["id"]:
                f["parent"] = ""
            if not QColor(f.get("color", "")).isValid():
                f["color"] = random.choice(PALETTE)
        for s in self.items:
            s.setdefault("id", uuid.uuid4().hex)
            s.setdefault("pwd", "")
            s.setdefault("proto", "ssh")
            if s.get("folder") not in ids:
                s["folder"] = ""
        for proto in ("rdp", "ssh"):
            self.normalize_colors(proto)

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 3, "lang": self.lang, "settings": self.settings,
                           "folders": self.folders, "sessions": self.items},
                          f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            QMessageBox.warning(None, "RemoteTabs", tr("save_fail", self.path, e))

    # ---- phiên ----------------------------------------------------------
    def add(self, d):
        d["id"] = uuid.uuid4().hex
        d.setdefault("pwd", "")
        d.setdefault("folder", "")
        self.items.append(d)
        self.save()

    def update(self, sid, **kw):
        for it in self.items:
            if it["id"] == sid:
                it.update(kw)
        self.save()

    def remove(self, sid):
        self.items = [i for i in self.items if i["id"] != sid]
        self.save()

    # ---- thư mục --------------------------------------------------------
    def folder(self, fid):
        for f in self.folders:
            if f["id"] == fid:
                return f
        return None

    def pick_color(self, proto, parent):
        """Màu ngẫu nhiên, khác mọi thư mục anh/em cùng cấp."""
        sib = [f for f in self.folders if f["proto"] == proto and f["parent"] == parent]
        used = {f["color"] for f in sib}
        free = [c for c in PALETTE if c not in used]
        if not free:                                   # hết màu: chỉ cần khác thư mục liền trước
            free = [c for c in PALETTE if c != sib[-1]["color"]]
        return random.choice(free)

    def add_folder(self, proto, name, parent=""):
        f = {"id": uuid.uuid4().hex, "proto": proto, "name": name, "parent": parent,
             "color": self.pick_color(proto, parent), "expanded": True}
        self.folders.append(f)
        self.save()
        return f

    def rename_folder(self, fid, name):
        f = self.folder(fid)
        if f:
            f["name"] = name
            self.save()

    def set_expanded(self, fid, value):
        f = self.folder(fid)
        if f and f.get("expanded") != value:
            f["expanded"] = value
            self.save()

    def descendants(self, fid):
        out = [fid]
        for f in self.folders:
            if f["parent"] == fid:
                out += self.descendants(f["id"])
        return out

    def count_inside(self, fid):
        ids = set(self.descendants(fid))
        return (len(ids) - 1) + sum(1 for s in self.items if s["folder"] in ids)

    def delete_folder(self, fid):
        ids = set(self.descendants(fid))
        self.folders = [f for f in self.folders if f["id"] not in ids]
        self.items = [s for s in self.items if s["folder"] not in ids]
        for proto in ("rdp", "ssh"):
            self.normalize_colors(proto)
        self.save()

    def normalize_colors(self, proto):
        """Đảm bảo hai thư mục cạnh nhau (cùng cấp, liền kề) không trùng màu."""
        groups = {}
        for f in self.folders:
            if f["proto"] == proto:
                groups.setdefault(f["parent"], []).append(f)
        for lst in groups.values():
            for i in range(1, len(lst)):
                if lst[i]["color"] == lst[i - 1]["color"]:
                    bad = {lst[i - 1]["color"]}
                    if i + 1 < len(lst):
                        bad.add(lst[i + 1]["color"])
                    choices = [c for c in PALETTE if c not in bad] or \
                              [c for c in PALETTE if c != lst[i - 1]["color"]]
                    lst[i]["color"] = random.choice(choices)

    def folder_options(self, proto):
        """[(id, nhãn thụt lề)] theo thứ tự cây, dùng cho combobox chọn thư mục."""
        out = []

        def walk(pid, depth):
            for f in self.folders:
                if f["proto"] == proto and f["parent"] == pid:
                    out.append((f["id"], "      " * depth + "▸ " + f["name"]))
                    walk(f["id"], depth + 1)
        walk("", 0)
        return out

    def apply_layout(self, proto, struct):
        """Ghi lại cấu trúc cây sau khi kéo thả. struct = [("f", id, [con...]) | ("s", id)]."""
        fmap = {f["id"]: f for f in self.folders if f["proto"] == proto}
        smap = {s["id"]: s for s in self.items if s.get("proto") == proto}
        nf, ns = [], []

        def walk(nodes, parent):
            for n in nodes:
                if n[0] == "f" and n[1] in fmap:
                    f = fmap.pop(n[1])
                    f["parent"] = parent
                    nf.append(f)
                    walk(n[2], f["id"])
                elif n[0] == "s" and n[1] in smap:
                    s = smap.pop(n[1])
                    s["folder"] = parent
                    ns.append(s)
        walk(struct, "")
        for f in fmap.values():
            f["parent"] = ""
            nf.append(f)
        for s in smap.values():
            s["folder"] = ""
            ns.append(s)
        self.folders = [f for f in self.folders if f["proto"] != proto] + nf
        self.items = [s for s in self.items if s.get("proto") != proto] + ns
        self.normalize_colors(proto)
        self.save()


def session_title(s):
    return s.get("name") or f'{s.get("user") or "?"}@{s["host"]}'


# --------------------------------------------------------------------------
# Hộp thoại
# --------------------------------------------------------------------------
class SessionDialog(QDialog):
    def __init__(self, parent, store, session=None, proto="rdp", folder=""):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(tr("dlg_edit") if session else tr("dlg_add"))
        self.setMinimumWidth(400)
        if session:
            proto, folder = session["proto"], session.get("folder", "")
        form = QFormLayout(self)
        self.proto = QComboBox()
        self.proto.addItem(tr("p_rdp"), "rdp")
        self.proto.addItem(tr("p_ssh"), "ssh")
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("f_name_ph"))
        self.host = QLineEdit()
        self.host.setPlaceholderText(tr("f_host_ph"))
        self.port = QLineEdit(str(DEFAULT_PORT[proto]))
        self.user = QLineEdit()
        self.folder = QComboBox()
        form.addRow(tr("f_proto"), self.proto)
        form.addRow(tr("f_folder"), self.folder)
        form.addRow(tr("f_name"), self.name)
        form.addRow(tr("f_host"), self.host)
        form.addRow(tr("f_port"), self.port)
        form.addRow(tr("f_user"), self.user)
        self._x11 = True if not session else bool(session.get("x11"))   # giữ nguyên trường x11 trong sessions.json
        self.kind = QComboBox()
        for val, key in (("", "kind_ssh"), ("ftp", "kind_ftp"), ("ftps", "kind_ftps")):
            self.kind.addItem(tr(key), val)
        self.kind_lbl = QLabel(tr("f_kind"))
        form.insertRow(1, self.kind_lbl, self.kind)
        self.keyfile = QLineEdit()
        self.keyfile.setPlaceholderText(tr("f_key_ph"))
        kb = QPushButton("…")
        kb.setFixedWidth(36)
        kb.clicked.connect(self._pick_key)
        kh = QHBoxLayout()
        kh.addWidget(self.keyfile, 1)
        kh.addWidget(kb)
        self.key_lbl = QLabel(tr("f_key"))
        form.addRow(self.key_lbl, kh)
        self.key_row = kh
        self.prompt = QComboBox()
        for val, key in (("", "prompt_follow"), ("off", "prompt_off"),
                         ("powerline", "prompt_powerline"), ("clean", "prompt_clean"),
                         ("cwd", "prompt_cwd")):
            self.prompt.addItem(tr(key), val)
        self.prompt_lbl = QLabel(tr("f_prompt"))
        form.addRow(self.prompt_lbl, self.prompt)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setObjectName("primary")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self._last_default = DEFAULT_PORT[proto]
        self.proto.setCurrentIndex(0 if proto == "rdp" else 1)
        self._ssh_rows(proto == "ssh")
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._fill_folders(folder)
        self.proto.currentIndexChanged.connect(self._proto_changed)
        if session:
            self.name.setText(session.get("name", ""))
            self.host.setText(session["host"])
            self.port.setText(str(session["port"]))
            self.user.setText(session.get("user", ""))
            self.keyfile.setText(session.get("keyfile", ""))
            self.prompt.setCurrentIndex(max(0, self.prompt.findData(session.get("prompt", ""))))
            self.kind.setCurrentIndex(max(0, self.kind.findData(session.get("kind", ""))))
            self._ssh_rows(proto == "ssh")
        self.host.setFocus()

    def _pick_key(self):
        start = os.path.dirname(self.keyfile.text().strip()) or os.path.expanduser("~/.ssh")
        path, _ = QFileDialog.getOpenFileName(self, tr("f_key"), start, "*")
        if path:
            self.keyfile.setText(path)

    def _ssh_rows(self, on):
        key_on = on and self.kind.currentData() in ("", None)
        self.key_lbl.setVisible(key_on)
        for i in range(self.key_row.count()):
            self.key_row.itemAt(i).widget().setVisible(key_on)
        self.kind.setVisible(on)
        self.kind_lbl.setVisible(on)
        shell = on and not self.kind.currentData()
        self.prompt.setVisible(shell)
        self.prompt_lbl.setVisible(shell)

    def _kind_changed(self):
        """FTP/FTPS dùng cổng 21: tự đổi cổng nếu đang là cổng mặc định của kiểu kia."""
        ftp = bool(self.kind.currentData())
        if self.port.text().strip() in ("", "22", "21"):
            self.port.setText("21" if ftp else "22")
        self._last_default = 21 if ftp else 22
        self._ssh_rows(self.proto.currentData() == "ssh")

    def _fill_folders(self, select=""):
        self.folder.clear()
        self.folder.addItem(tr("f_root"), "")
        for fid, label in self.store.folder_options(self.proto.currentData()):
            f = self.store.folder(fid)
            self.folder.addItem(folder_icon(f["color"]), label, fid)
        i = self.folder.findData(select)
        self.folder.setCurrentIndex(max(0, i))

    def _proto_changed(self):
        new_default = DEFAULT_PORT[self.proto.currentData()]
        if self.port.text().strip() in ("", str(self._last_default)):
            self.port.setText(str(new_default))
        self._last_default = new_default
        if new_default == 22 and self.kind.currentData():
            if self.port.text().strip() == "22":
                self.port.setText("21")
            self._last_default = 21
        self._ssh_rows(self.proto.currentData() == "ssh")
        self._fill_folders("")

    def _ok(self):
        if not self.host.text().strip():
            self.host.setFocus()
            return
        try:
            p = int(self.port.text())
            assert 0 < p < 65536
        except Exception:
            self.port.setFocus()
            return
        self.accept()

    def result_dict(self):
        return {"proto": self.proto.currentData(),
                "folder": self.folder.currentData() or "",
                "name": self.name.text().strip(),
                "host": self.host.text().strip(),
                "port": int(self.port.text()),
                "user": self.user.text().strip(),
                "x11": self.proto.currentData() == "ssh" and not self.kind.currentData() and self._x11,
                "keyfile": self.keyfile.text().strip() if self.proto.currentData() == "ssh" and not self.kind.currentData() else "",
                "prompt": self.prompt.currentData() if self.proto.currentData() == "ssh" else "",
                "kind": self.kind.currentData() if self.proto.currentData() == "ssh" else ""}


class PasswordDialog(QDialog):
    def __init__(self, parent, session):
        super().__init__(parent)
        self.setWindowTitle(tr("login"))
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        who = f'{session.get("user") or "?"}@{session["host"]}:{session["port"]}'
        lay.addWidget(QLabel(f"<b>{who}</b>  ({session['proto'].upper()})"))
        self.pwd = QLineEdit()
        self.pwd.setEchoMode(QLineEdit.Password)
        self.pwd.setPlaceholderText(tr("pwd_key") if session.get("keyfile") else
                                   tr("pwd_ssh") if session["proto"] == "ssh" else tr("pwd_rdp"))
        lay.addWidget(self.pwd)
        self.save = QCheckBox(tr("save_pwd"))
        self.save.setEnabled(IS_WIN)
        self.save.setVisible(not session.get("transient"))
        lay.addWidget(self.save)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setObjectName("primary")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.pwd.setFocus()


# --------------------------------------------------------------------------
# Trang chủ: hai khối RDP | SSH cạnh nhau, mỗi khối là một cây thư mục
# --------------------------------------------------------------------------
KIND = Qt.UserRole
IDR = Qt.UserRole + 1
BLOCK_ACCENT = {"rdp": "#4c9aff", "ssh": "#3ddc97"}


class TextDialog(QDialog):
    """Hộp thoại hiển thị văn bản (báo cáo chẩn đoán) có nút sao chép."""

    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 520)
        lay = QVBoxLayout(self)
        self.edit = QPlainTextEdit(text)
        self.edit.setReadOnly(True)
        self.edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        lay.addWidget(self.edit, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        b_copy = QPushButton(tr("copy"))
        b_copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.edit.toPlainText()))
        b_close = QPushButton("OK")
        b_close.setObjectName("primary")
        b_close.clicked.connect(self.accept)
        row.addWidget(b_copy)
        row.addWidget(b_close)
        lay.addLayout(row)


class SettingsDialog(QDialog):
    def __init__(self, parent, store):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(tr("settings"))
        self.setMinimumWidth(780)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        self.f = {}

        def head(text):
            lb = QLabel(f"<b>{text}</b>")
            lb.setStyleSheet(f"color:{C_ACCENT}; padding-top:8px;")
            form.addRow(lb)

        def row(key, label, ph, flt=None):
            e = QLineEdit(store.settings.get(key, ""))
            e.setPlaceholderText(ph)
            self.f[key] = e
            if flt is None:
                form.addRow(label, e)
                return
            h = QHBoxLayout()
            h.addWidget(e, 1)
            b = QPushButton(tr("browse"))
            b.clicked.connect(lambda _=False, ed=e, f=flt: self._browse(ed, f))
            h.addWidget(b)
            form.addRow(label, h)

        head(tr("set_group_rdp"))
        row("rdp_control", tr("set_rdp_control"), tr("set_rdp_control_ph"))
        row("rdp_dll", tr("set_rdp_dll"), tr("set_rdp_dll_ph"), "DLL (*.dll);;*.*")
        self.fskeys_cb = QComboBox()
        for val, key in (("remote", "fs_keys_remote"), ("local", "fs_keys_local")):
            self.fskeys_cb.addItem(tr(key), val)
        self.fskeys_cb.setCurrentIndex(max(0, self.fskeys_cb.findData(store.settings.get("rdp_fs_keys") or "remote")))
        form.addRow(tr("set_fs_keys"), self.fskeys_cb)
        head(tr("set_group_x11"))
        row("xserver", tr("set_xserver"), tr("set_xserver_ph"), "X server (*.exe);;*.*")
        row("xserver_args", tr("set_xargs"), tr("set_xargs_ph"))
        row("x11_display", tr("set_xdisplay"), tr("set_xdisplay_ph"))
        head(tr("set_group_winscp"))
        row("winscp", tr("set_winscp"), tr("set_winscp_ph"), "WinSCP (*.exe);;*.*")
        row("editor", tr("set_editor"), tr("set_editor_ph"), "Programs (*.exe);;*.*")
        self.open_cb = QComboBox()
        self.open_cb.addItem(tr("open_editor"), "editor")
        self.open_cb.addItem(tr("open_system"), "system")
        self.open_cb.setCurrentIndex(max(0, self.open_cb.findData(store.settings.get("open_default") or "editor")))
        form.addRow(tr("set_open"), self.open_cb)
        self.to_sb = QSpinBox()
        self.to_sb.setRange(5, 300)
        self.to_sb.setSuffix(" s")
        self.to_sb.setValue(int(store.settings.get("ssh_timeout") or 30))
        form.addRow(tr("set_timeout"), self.to_sb)
        head(tr("set_group_term"))
        row("term_font", tr("set_term_font"), tr("set_term_font_ph"))
        row("term_font_size", tr("set_term_size"), tr("set_term_size_ph"))
        self.prompt_cb = QComboBox()
        for val, key in (("off", "prompt_off"), ("powerline", "prompt_powerline"), ("clean", "prompt_clean"),
                         ("cwd", "prompt_cwd")):
            self.prompt_cb.addItem(tr(key), val)
        self.prompt_cb.setCurrentIndex(max(0, self.prompt_cb.findData(store.settings.get("prompt_theme") or PROMPT_DEFAULT)))
        form.addRow(tr("set_prompt"), self.prompt_cb)
        head(tr("set_group_ui"))
        self.theme_cb = QComboBox()
        for val, key in (("dark", "theme_dark"), ("light", "theme_light"), ("system", "theme_system")):
            self.theme_cb.addItem(tr(key), val)
        self.theme_cb.setCurrentIndex(max(0, self.theme_cb.findData(store.settings.get("theme") or "dark")))
        form.addRow(tr("set_theme"), self.theme_cb)
        self.tb_cb = QComboBox()
        self._tb_color = store.settings.get("tabbar_color", "")
        self._tb_fill()
        self.tb_cb.activated.connect(self._tb_picked)
        form.addRow(tr("set_tabbar"), self.tb_cb)
        self._kind_colors = {k: store.settings.get("tabc_" + k, "") for k in TAB_KINDS}
        self._kind_btn = {}
        for k, key in (("rdp", "tabk_rdp"), ("ssh", "tabk_ssh"), ("sftp", "tabk_sftp")):
            hb = QHBoxLayout()
            btn = QPushButton()
            btn.setMinimumWidth(150)
            btn.clicked.connect(lambda _=False, k=k: self._kind_pick(k))
            rs = QPushButton(tr("tabk_reset"))
            rs.clicked.connect(lambda _=False, k=k: self._kind_set(k, ""))
            hb.addWidget(btn)
            hb.addWidget(rs)
            hb.addStretch(1)
            self._kind_btn[k] = btn
            self._kind_set(k, self._kind_colors[k])
            form.addRow(tr(key), hb)
        lay.addLayout(form)
        note = QLabel(tr("set_note"))
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{C_MUTED}; font-size:12px;")
        lay.addWidget(note)
        row_b = QHBoxLayout()
        b_diag = QPushButton(tr("rdp_diag"))
        b_diag.clicked.connect(self._diagnose)
        row_b.addWidget(b_diag)
        b_reg = QPushButton(tr("reg_rdp"))
        b_reg.clicked.connect(lambda: self._register(False))
        b_unreg = QPushButton(tr("unreg_rdp"))
        b_unreg.clicked.connect(lambda: self._register(True))
        row_b.addWidget(b_reg)
        row_b.addWidget(b_unreg)
        row_b.addStretch(1)
        ver = QLabel("RemoteTabs v" + APP_VERSION)
        ver.setStyleSheet(f"color:{C_MUTED};")
        row_b.addWidget(ver)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setObjectName("primary")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        row_b.addWidget(bb)
        lay.addLayout(row_b)

    TB_PRESETS = ("#1f3a5f", "#3b2a5c", "#14532d", "#5c2a2a", "#4a3b1a", "#0f4c5c", "#f3e3b8", "#d6e4f7", "#dcefd8")

    def _swatch(self, color):
        pm = QPixmap(22, 14)
        pm.fill(QColor(color) if color else QColor(P["bar"]))
        pa = QPainter(pm)
        pa.setPen(QColor("#888888"))
        pa.drawRect(0, 0, 21, 13)
        pa.end()
        return QIcon(pm)

    def _tb_fill(self):
        cb = self.tb_cb
        cb.clear()
        cb.addItem(self._swatch(""), tr("tabbar_default"), "")
        for c in self.TB_PRESETS:
            cb.addItem(self._swatch(c), c, c)
        if self._tb_color and self._tb_color not in self.TB_PRESETS:
            cb.addItem(self._swatch(self._tb_color), self._tb_color, self._tb_color)
        cb.addItem(tr("tabbar_custom"), "__custom__")
        cb.setCurrentIndex(max(0, cb.findData(self._tb_color)))

    def _kind_set(self, k, color):
        self._kind_colors[k] = color if theme.valid_hex(color) else ""
        b = self._kind_btn[k]
        b.setIcon(self._swatch(self._kind_colors[k]))
        b.setText(self._kind_colors[k] or tr("tabbar_default"))

    def _kind_pick(self, k):
        c = QColorDialog.getColor(QColor(self._kind_colors[k] or P["tb"]), self, tr("set_tabcolors"))
        if c.isValid():
            self._kind_set(k, c.name())

    def _tb_picked(self, i):
        v = self.tb_cb.itemData(i)
        if v == "__custom__":
            c = QColorDialog.getColor(QColor(self._tb_color or P["bar"]), self, tr("set_tabbar"))
            if c.isValid():
                self._tb_color = c.name()
            self._tb_fill()
            return
        self._tb_color = v

    def _browse(self, edit, flt):
        start = os.path.dirname(edit.text().strip()) or APP_DIR
        path, _ = QFileDialog.getOpenFileName(self, tr("browse"), start, flt)
        if path:
            edit.setText(os.path.normpath(path))

    def _register(self, undo):
        if not (IS_WIN and getattr(sys, "frozen", False)):
            QMessageBox.information(self, "RemoteTabs", tr("reg_rdp_dev"))
            return
        try:
            rdpfile.register_open_with(sys.executable, undo)
            QMessageBox.information(self, "RemoteTabs", tr("unreg_rdp_ok" if undo else "reg_rdp_ok"))
        except Exception as e:      # noqa: BLE001
            QMessageBox.warning(self, "RemoteTabs", str(e))

    def _diagnose(self):
        ctrl = self.f["rdp_control"].text().strip()
        dll = self.f["rdp_dll"].text().strip()
        if IS_WIN and QAxWidget is not None:
            ax, report = rdp_ctrl.create_control(QAxWidget, ctrl, dll, LANG)
            if ax is not None:
                ax.setParent(None)
                report = tr("rdp_diag_ok") + "\n\n" + report
        else:
            report = tr("rdp_win_only") + "\n\n" + rdp_ctrl.build_report([], dll, ctrl, "", LANG)
        TextDialog(self, tr("rdp_diag"), report).exec_()

    def _ok(self):
        self.store.settings = {k: e.text().strip() for k, e in self.f.items() if e.text().strip()}
        self.store.settings["prompt_theme"] = self.prompt_cb.currentData()
        self.store.settings["rdp_fs_keys"] = self.fskeys_cb.currentData()
        self.store.settings["theme"] = self.theme_cb.currentData()
        self.store.settings["open_default"] = self.open_cb.currentData()
        self.store.settings["ssh_timeout"] = str(self.to_sb.value())
        if theme.valid_hex(self._tb_color):
            self.store.settings["tabbar_color"] = self._tb_color
        for k, v in self._kind_colors.items():
            if theme.valid_hex(v):
                self.store.settings["tabc_" + k] = v
        self.store.save()
        refresh_config(self.store.settings)
        apply_theme(self.store.settings["theme"], self.store.settings.get("tabbar_color", ""),
                    {k: self.store.settings.get("tabc_" + k, "") for k in TAB_KINDS})
        self.accept()


def rdp_urls(mime):
    """Đường dẫn các file .rdp trong dữ liệu kéo thả."""
    if not mime.hasUrls():
        return []
    return [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and u.toLocalFile().lower().endswith(".rdp")]


class DnDTree(QTreeWidget):
    dropped = pyqtSignal()
    rdp_dropped = pyqtSignal(list)

    def dragEnterEvent(self, e):
        if rdp_urls(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if rdp_urls(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        files = rdp_urls(e.mimeData())
        if files:
            e.acceptProposedAction()
            self.rdp_dropped.emit(files)
            return
        super().dropEvent(e)
        self.dropped.emit()


class ProtoBlock(QFrame):
    connect_requested = pyqtSignal(dict)
    sftp_requested = pyqtSignal(dict)
    changed = pyqtSignal()
    rdp_dropped = pyqtSignal(list)

    def __init__(self, store, proto):
        super().__init__()
        self.setObjectName("block")
        self.store = store
        self.proto = proto
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.title = QLabel()
        head.addWidget(self.title)
        head.addStretch(1)
        self.b_folder = QPushButton()
        self.b_folder.clicked.connect(lambda: self.new_folder(""))
        self.b_add = QPushButton()
        self.b_add.setObjectName("primary")
        self.b_add.clicked.connect(lambda: self.add_session(""))
        head.addWidget(self.b_folder)
        head.addWidget(self.b_add)
        lay.addLayout(head)

        self.tree = DnDTree()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(18)
        self.tree.setIconSize(QSize(20, 16))
        self.tree.setAnimated(True)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemExpanded.connect(lambda it: self._expanded(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._expanded(it, False))
        self.tree.dropped.connect(lambda: QTimer.singleShot(0, self._apply_drop))
        self.tree.rdp_dropped.connect(self.rdp_dropped.emit)
        lay.addWidget(self.tree, 1)
        self.retranslate()

    def retranslate(self):
        c = BLOCK_ACCENT[self.proto]
        sub = tr(self.proto + "_sub")
        self.title.setText(f"<span style='font-size:17px; font-weight:600; color:{c}'>"
                           f"{self.proto.upper()}</span>"
                           f"<span style='color:{C_MUTED}'>  ·  {sub}</span>")
        self.b_folder.setText(tr("add_folder"))
        self.b_add.setText(tr("add_session"))
        self.refresh()

    # ---- vẽ cây ---------------------------------------------------------
    def refresh(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        folders = [f for f in self.store.folders if f["proto"] == self.proto]
        sessions = [s for s in self.store.items if s.get("proto") == self.proto]
        self._fill(self.tree, "", None, folders, sessions)
        if not folders and not sessions:
            it = QTreeWidgetItem(self.tree, [tr("empty")])
            it.setFlags(Qt.NoItemFlags)
            it.setForeground(0, QBrush(QColor(C_MUTED)))
        self.tree.blockSignals(False)

    def _fill(self, parent, pid, col, folders, sessions):
        for f in [x for x in folders if x["parent"] == pid]:
            fcol = QColor(f["color"])
            it = QTreeWidgetItem(parent, [f["name"]])
            it.setData(0, KIND, "f")
            it.setData(0, IDR, f["id"])
            it.setIcon(0, folder_icon(f["color"]))
            it.setForeground(0, QBrush(fcol))
            font = it.font(0)
            font.setBold(True)
            it.setFont(0, font)
            bg = QColor(fcol)
            bg.setAlpha(40)
            it.setBackground(0, QBrush(bg))
            self._fill(it, f["id"], fcol, folders, sessions)
            it.setExpanded(bool(f.get("expanded", True)))
        for s in [x for x in sessions if x["folder"] == pid]:
            text = f'{session_title(s)}     {s.get("user") or "?"}@{s["host"]}:{s["port"]}'
            if s.get("pwd"):
                text += "   🔑"
            if s.get("kind") in ("ftp", "ftps"):
                text += f'   [{s["kind"].upper()}]'
            elif s.get("x11"):
                text += "   [X11]"
            it = QTreeWidgetItem(parent, [text])
            it.setData(0, KIND, "s")
            it.setData(0, IDR, s["id"])
            it.setIcon(0, dot_icon(col.name() if col is not None else C_MUTED))
            it.setFlags(it.flags() & ~Qt.ItemIsDropEnabled)

    def _session(self, sid):
        for s in self.store.items:
            if s["id"] == sid:
                return s
        return None

    # ---- tương tác ------------------------------------------------------
    def _clicked(self, item, _col):
        if item.data(0, KIND) == "s":
            s = self._session(item.data(0, IDR))
            if s:
                self.connect_requested.emit(dict(s))

    def _expanded(self, item, value):
        if item.data(0, KIND) == "f":
            self.store.set_expanded(item.data(0, IDR), value)

    def _struct(self, parent):
        out = []
        for i in range(parent.childCount()):
            c = parent.child(i)
            k = c.data(0, KIND)
            if k == "f":
                out.append(("f", c.data(0, IDR), self._struct(c)))
            elif k == "s":
                out.append(("s", c.data(0, IDR)))
        return out

    def _apply_drop(self):
        self.store.apply_layout(self.proto, self._struct(self.tree.invisibleRootItem()))
        self.changed.emit()

    def add_session(self, folder_id=""):
        dlg = SessionDialog(self, self.store, proto=self.proto, folder=folder_id)
        if dlg.exec_():
            self.store.add(dlg.result_dict())
            self.changed.emit()

    def new_folder(self, parent_id=""):
        name, ok = QInputDialog.getText(self, tr("folder_name"), tr("folder_name") + ":",
                                        text=tr("new_folder"))
        if ok and name.strip():
            self.store.add_folder(self.proto, name.strip(), parent_id)
            self.changed.emit()

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        kind = item.data(0, KIND) if item is not None else None
        m = QMenu(self)
        if kind == "s":
            s = self._session(item.data(0, IDR))
            if not s:
                return
            a_conn = m.addAction(tr("m_connect"))
            a_sftp = m.addAction(tr("m_sftp")) if s["proto"] == "ssh" and not s.get("kind") else None
            a_edit = m.addAction(tr("m_edit"))
            a_clr = m.addAction(tr("m_clear_pwd")) if s.get("pwd") else None
            a_del = m.addAction(tr("m_del_session"))
            act = m.exec_(self.tree.viewport().mapToGlobal(pos))
            if act is None:
                return
            if act == a_conn:
                self.connect_requested.emit(dict(s))
            elif a_sftp is not None and act == a_sftp:
                self.sftp_requested.emit(dict(s))
            elif act == a_edit:
                dlg = SessionDialog(self, self.store, session=s)
                if dlg.exec_():
                    self.store.update(s["id"], **dlg.result_dict())
                    self.changed.emit()
            elif a_clr is not None and act == a_clr:
                self.store.update(s["id"], pwd="")
                self.changed.emit()
            elif act == a_del:
                self.store.remove(s["id"])
                self.changed.emit()
        elif kind == "f":
            fid = item.data(0, IDR)
            f = self.store.folder(fid)
            a_ses = m.addAction(tr("m_session_here"))
            a_sub = m.addAction(tr("m_sub_folder"))
            a_ren = m.addAction(tr("m_rename"))
            a_del = m.addAction(tr("m_del_folder"))
            act = m.exec_(self.tree.viewport().mapToGlobal(pos))
            if act is None:
                return
            if act == a_ses:
                self.add_session(fid)
            elif act == a_sub:
                self.new_folder(fid)
            elif act == a_ren:
                name, ok = QInputDialog.getText(self, tr("folder_name"), tr("folder_name") + ":",
                                                text=f["name"])
                if ok and name.strip():
                    self.store.rename_folder(fid, name.strip())
                    self.changed.emit()
            elif act == a_del:
                n = self.store.count_inside(fid)
                if n:
                    r = QMessageBox.question(self, "RemoteTabs",
                                             tr("confirm_del_folder", f["name"], n))
                    if r != QMessageBox.Yes:
                        return
                self.store.delete_folder(fid)
                self.changed.emit()
        else:
            a_f = m.addAction(tr("m_new_folder"))
            a_s = m.addAction(tr("m_new_session"))
            act = m.exec_(self.tree.viewport().mapToGlobal(pos))
            if act == a_f:
                self.new_folder("")
            elif act == a_s:
                self.add_session("")


class FlagButton(QToolButton):
    def __init__(self, code):
        super().__init__()
        self.code = code
        self.setObjectName("flag")
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setIcon(flag_icon(code))
        self.setIconSize(QSize(30, 20))
        self.setCursor(Qt.PointingHandCursor)


class NewTabPage(QWidget):
    """Trang chủ."""
    connect_requested = pyqtSignal(dict)
    sftp_requested = pyqtSignal(dict)
    data_changed = pyqtSignal()
    language_changed = pyqtSignal(str)
    settings_requested = pyqtSignal()
    rdp_file_requested = pyqtSignal(str)
    _x_done = pyqtSignal(str, str)

    def __init__(self, store):
        super().__init__()
        self.setObjectName("newpage")
        self.store = store
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 12)
        outer.setSpacing(12)

        row = QHBoxLayout()
        row.setSpacing(18)
        self.blocks = {}
        for proto in ("rdp", "ssh"):
            b = ProtoBlock(store, proto)
            b.connect_requested.connect(self.connect_requested.emit)
            b.sftp_requested.connect(self.sftp_requested.emit)
            b.changed.connect(self.data_changed.emit)
            b.rdp_dropped.connect(lambda files: [self.rdp_file_requested.emit(f) for f in files])
            self.blocks[proto] = b
            row.addWidget(b, 1)
        outer.addLayout(row, 1)

        bottom = QHBoxLayout()
        self.hint = QLabel()
        self.hint.setStyleSheet(f"color:{C_MUTED}; font-size:12px;")
        bottom.addWidget(self.hint)
        bottom.addStretch(1)
        self.rbtn = QToolButton()
        self.rbtn.setObjectName("xbtn")
        self.rbtn.setText("📄 .rdp")
        self.rbtn.setCursor(Qt.PointingHandCursor)
        self.rbtn.clicked.connect(self._pick_rdp)
        bottom.addWidget(self.rbtn)
        bottom.addSpacing(6)
        self.xbtn = QToolButton()
        self.xbtn.setObjectName("xbtn")
        self.xbtn.setCursor(Qt.PointingHandCursor)
        self.xbtn.clicked.connect(self._x_toggle)
        self._x_busy = False
        self._x_done.connect(self._x_finished)
        bottom.addWidget(self.xbtn)
        bottom.addSpacing(6)
        self.gear = QToolButton()
        self.gear.setObjectName("gear")
        self.gear.setText("⚙")
        self.gear.setCursor(Qt.PointingHandCursor)
        self.gear.clicked.connect(self.settings_requested.emit)
        bottom.addWidget(self.gear)
        bottom.addSpacing(6)
        self.flags = {}
        for code in ("vi", "en"):
            fb = FlagButton(code)
            fb.clicked.connect(lambda _=False, c=code: self.language_changed.emit(c))
            self.flags[code] = fb
            bottom.addWidget(fb)
        outer.addLayout(bottom)
        self.retranslate()
        self._x_timer = QTimer(self)
        self._x_timer.timeout.connect(self.update_x)
        self._x_timer.start(1500)
        self.update_x()

    def _pick_rdp(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("open_rdp_file"), "", tr("rdp_file_filter"))
        if path:
            self.rdp_file_requested.emit(path)

    # ---- X11 server: bật / tắt thủ công ----------------------------------
    def update_x(self):
        info = XMGR.take_exit_info()
        if info:                            # X server tự thoát bất ngờ -> nói rõ lý do
            body = tr("x11_died", info["code"], f"{info['after']:.1f}", info["log"] or "-")
            if info["tail"]:
                body += "\n\n" + info["tail"]
            QMessageBox.warning(self, "RemoteTabs", body)
        ext = CONFIG["x11_display"]
        if self._x_busy:
            st, tip, txt = "busy", tr("x11_starting"), "X11 …"
        elif XMGR.running():
            st, tip, txt = "ours", tr("x11_btn_stop", f"127.0.0.1:{XMGR.port - 6000}"), "X11 ■"
        elif ext:
            st, tip, txt = "external", tr("x11_btn_ext", ext), "X11 ⇄"
        else:
            st, tip, txt = "stopped", tr("x11_btn_start"), "X11 ▶"
        self.xbtn.setText(txt)
        self.xbtn.setToolTip(tip)
        if self.xbtn.property("state") != st:
            self.xbtn.setProperty("state", st)
            self.xbtn.style().unpolish(self.xbtn)
            self.xbtn.style().polish(self.xbtn)

    def _x_toggle(self):
        if self._x_busy or CONFIG["x11_display"]:
            return
        if XMGR.running():
            XMGR.stop()
            self.update_x()
            return
        self._x_busy = True
        self.update_x()

        def work():
            try:
                XMGR.start(CONFIG["xserver"], CONFIG["xserver_args"], APP_DIR)
                self._x_done.emit("", "")
            except x11fwd.X11Error as e:
                self._x_done.emit(e.code, e.detail)
            except Exception as e:          # noqa: BLE001
                self._x_done.emit("startfail", str(e))
        threading.Thread(target=work, daemon=True).start()

    def _x_finished(self, code, detail):
        self._x_busy = False
        self.update_x()
        if code:
            key = {"noserver": "ssh_x11_noserver", "badpath": "ssh_x11_badpath",
                   "startfail": "ssh_x11_startfail"}.get(code, "ssh_x11_startfail")
            msg = tr(key, detail) if detail else tr(key)
            QMessageBox.warning(self, "RemoteTabs", tr("x11_fail", msg))

    def retranslate(self):
        self.hint.setStyleSheet(f"color:{C_MUTED}; font-size:12px;")
        self.hint.setText(tr("hint"))
        self.gear.setToolTip(tr("settings"))
        if hasattr(self, "rbtn"):
            self.rbtn.setToolTip(tr("open_rdp_tip"))
        if hasattr(self, "xbtn"):
            self.update_x()
        for code, fb in self.flags.items():
            fb.setChecked(code == LANG)
            fb.setToolTip(tr("lang_" + code))
        for b in self.blocks.values():
            b.retranslate()

    def refresh(self):
        for b in self.blocks.values():
            b.refresh()

    def focus_in(self):
        self.blocks["rdp"].tree.setFocus()

    def shutdown(self):
        pass


# --------------------------------------------------------------------------
# SSH terminal
# --------------------------------------------------------------------------
ANSI = {
    "black": "#1e1e1e", "red": "#cd3131", "green": "#0dbc79", "brown": "#e5e510",
    "blue": "#2472c8", "magenta": "#bc3fbc", "cyan": "#11a8cd", "white": "#e5e5e5",
    "brightblack": "#7f7f7f", "brightred": "#f14c4c", "brightgreen": "#23d18b",
    "brightbrown": "#f5f543", "brightblue": "#3b8eea", "brightmagenta": "#d670d6",
    "brightcyan": "#29b8db", "brightwhite": "#ffffff",
}
TERM_BG = QColor(P["term_bg"])
TERM_FG = QColor(P["term_fg"])
SEL_BG = QColor(P["term_sel"])

SS3 = {Qt.Key_Up: "A", Qt.Key_Down: "B", Qt.Key_Right: "C", Qt.Key_Left: "D",
       Qt.Key_Home: "H", Qt.Key_End: "F"}
TILDE = {Qt.Key_Insert: 2, Qt.Key_Delete: 3, Qt.Key_PageUp: 5, Qt.Key_PageDown: 6,
         Qt.Key_F5: 15, Qt.Key_F6: 17, Qt.Key_F7: 18, Qt.Key_F8: 19,
         Qt.Key_F9: 20, Qt.Key_F10: 21, Qt.Key_F11: 23, Qt.Key_F12: 24}
FKEYS = {Qt.Key_F1: "P", Qt.Key_F2: "Q", Qt.Key_F3: "R", Qt.Key_F4: "S"}


class TermScreen(pyte.Screen):
    """pyte.Screen có thêm scrollback (các dòng bị đẩy ra khỏi đầu màn hình)."""

    def __init__(self, columns, lines, maxhist=5000):
        self.history = deque(maxlen=maxhist)
        super().__init__(columns, lines)

    def index(self):
        top, bottom = self.margins or pyte.screens.Margins(0, self.lines - 1)
        if self.cursor.y == bottom and top == 0:
            self.history.append(dict(self.buffer[0]))
        super().index()

    def resize(self, lines=None, columns=None):
        """Như terminal thật: khi thu nhỏ chiều cao, chỉ đẩy các dòng phía trên
        con trỏ vào scrollback (pyte gốc xoá dòng trên cùng và làm lệch con trỏ)."""
        lines = lines or self.lines
        columns = columns or self.columns
        if lines == self.lines and columns == self.columns:
            return
        self.dirty.update(range(max(lines, self.lines)))
        if lines < self.lines:
            shift = max(0, self.cursor.y - lines + 1)
            for y in range(shift):
                self.history.append(dict(self.buffer[y]))
            for y in range(lines):
                self.buffer[y] = self.buffer[y + shift]
            for y in [y for y in self.buffer if y >= lines]:
                del self.buffer[y]
            self.cursor.y = max(0, self.cursor.y - shift)
        if columns < self.columns:
            for line in self.buffer.values():
                for x in range(columns, self.columns):
                    line.pop(x, None)
        self.lines, self.columns = lines, columns
        self.set_margins()
        self.cursor.x = min(self.cursor.x, columns - 1)
        self.cursor.y = min(self.cursor.y, lines - 1)


class SshTerminal(QWidget):
    close_requested = pyqtSignal()

    def restyle(self):
        self.update()
    _rx = pyqtSignal(bytes)
    _msg = pyqtSignal(str)
    _ended = pyqtSignal(int)
    _ready = pyqtSignal()

    def __init__(self, session, password):
        super().__init__()
        self.s = session
        self.password = password or None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_InputMethodEnabled, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setMouseTracking(False)
        self.setCursor(Qt.IBeamCursor)

        self.font_n = pick_terminal_font()
        self.font_b = QFont(self.font_n)
        self.font_b.setBold(True)
        fm = QFontMetricsF(self.font_n)
        self.cw = max(1.0, fm.horizontalAdvance("M"))
        self.chh = max(1.0, float(fm.height()))
        self.asc = fm.ascent()

        self.screen = TermScreen(80, 24)
        self.screen.write_process_input = self._reply
        self.stream = pyte.ByteStream(self.screen)
        self.offset = 0          # số dòng đang cuộn ngược lên
        self.sel_a = None        # (chỉ số dòng tuyệt đối, cột)
        self.sel_b = None
        self._colors = {}
        self._app_cursor = False
        self._bracketed = False

        self._cli = None
        self._chan = None
        self._alive = False
        self._gen = 0
        self._stop = False

        # đẩy prompt đẹp: None | "wait" | "probe" | "load"
        self._inj = None
        self._mbuf = b""
        self.cwd = ""                # thư mục hiện tại trên server (từ OSC 7 do prompt đẩy vào phát ra)
        self._cwd_seen = False       # đã từng nhận OSC 7 -> self.cwd luôn cập nhật, không cần hỏi shell
        self._cwd_cb = None          # hàm chờ kết quả hỏi thư mục hiện tại (query_cwd)
        self._osc_hold = b""
        self._inj_quiet = QTimer(self)
        self._inj_quiet.setSingleShot(True)
        self._inj_quiet.timeout.connect(self._inj_tick)
        self._inj_guard = QTimer(self)
        self._inj_guard.setSingleShot(True)
        self._inj_guard.timeout.connect(self._inj_abort)

        self._rx.connect(self._on_rx)
        self._msg.connect(self._on_msg)
        self._ended.connect(self._on_ended)
        self._ready.connect(self._on_ready)
        QTimer.singleShot(0, self.connect_ssh)

    # ---- kết nối ---------------------------------------------------------
    def focus_in(self):
        self.setFocus()

    def _print(self, text):
        self.stream.feed(text.replace("\n", "\r\n").encode("utf-8"))
        self.update()

    def connect_ssh(self):
        self._gen += 1
        gen = self._gen
        self._stop = False
        self._app_cursor = self._bracketed = False
        self._inj_quiet.stop()
        self._inj_guard.stop()
        self._mbuf = b""
        self._osc_hold = b""
        self._cwd_seen = False
        self._cwd_done(None)
        self._inj = "wait" if self._theme() else None
        self.screen.reset()
        who = f"{self.s.get('user')}@{self.s['host']}:{self.s['port']}"
        self._print(f"\x1b[36m{tr('ssh_connecting', who)}\x1b[0m\n")
        cols, rows = self.screen.columns, self.screen.lines
        t = threading.Thread(target=self._run, args=(gen, cols, rows), daemon=True)
        t.start()

    def _x11_report(self, code, detail):
        """Sự cố phát sinh khi ứng dụng GUI trên server kết nối vào X11 (chạy ở luồng khác)."""
        if code == "unreach":
            self._msg.emit(f"\x1b[31m{tr('x11_run_unreach', detail)}\x1b[0m\n")
        elif code == "badcookie":
            self._msg.emit(f"\x1b[33m{tr('x11_run_cookie', tr('x11_ck_none' if detail == 'none' else 'x11_ck_other'))}\x1b[0m\n")
        elif code == "refused":
            self._msg.emit(f"\x1b[31m{tr('x11_run_refused', (': ' + detail) if detail else '')}\x1b[0m\n")

    def _prepare_x11(self):
        """Dùng X server ĐÃ được bật thủ công (không tự khởi động). Trả về (relay | None, [(màu ANSI, thông báo)])."""
        notes = []
        if str(self.s.get("x11", "")).lower() in ("off", "no", "disabled"):   # chỉ giá trị "off" mới tắt riêng một phiên
            return None, notes
        try:
            tgt = XMGR.target(CONFIG["x11_display"])
        except x11fwd.X11Error as e:
            if e.code == "notrunning":
                notes.append(("33", tr("ssh_x11_off")))
            else:
                notes.append(("31", tr("ssh_x11_unreach", e.detail)))
            return None, notes
        return x11fwd.X11Relay(tgt.host, tgt.port, XMGR.fake, tgt.cookie, report=self._x11_report), notes

    def _run(self, gen, cols, rows):
        cli = None
        reason = 0
        try:
            cli = sshcompat.connect(self.s["host"], int(self.s["port"]),
                                    username=self.s.get("user") or None,
                                    password=self.password, allow_agent=True, look_for_keys=True,
                                    **({"keyfile": self.s["keyfile"]} if self.s.get("keyfile") else {}))
            if gen != self._gen:
                cli.close()
                return
            transport = cli.get_transport()
            transport.set_keepalive(30)
            relay, notes = self._prepare_x11()
            chan = transport.open_session()
            if relay is not None:
                try:        # phải gửi yêu cầu x11 trước khi mở shell
                    chan.request_x11(auth_cookie=binascii.hexlify(relay.fake),
                                     handler=relay.handler)
                    notes.append(("32", tr("ssh_x11_on", f"DISPLAY {relay.host}:{relay.port - 6000}")))
                except Exception:       # noqa: BLE001  server từ chối: vẫn mở shell thường
                    notes.append(("33", tr("ssh_x11_refused")))
                    try:        # paramiko đóng kênh khi yêu cầu bị từ chối -> mở kênh mới
                        chan.close()
                    except Exception:   # noqa: BLE001
                        pass
                    chan = transport.open_session()
            chan.get_pty(term="xterm-256color", width=cols, height=rows)
            chan.invoke_shell()
            self._cli, self._chan, self._alive = cli, chan, True
            self._ready.emit()
            self._msg.emit(f"\x1b[32m{tr('ssh_connected')}\x1b[0m\n")
            for color, text in notes:
                self._msg.emit(f"\x1b[{color}m{text}\x1b[0m\n")
            while gen == self._gen:
                data = chan.recv(65536)
                if not data:
                    break
                self._rx.emit(data)
            reason = 0
        except Exception as e:
            if gen == self._gen:
                reason = 1
                self._msg.emit(f"\x1b[31m{tr('ssh_error', e)}\x1b[0m\n")
        finally:
            if gen == self._gen:
                self._alive = False
                try:
                    if cli:
                        cli.close()
                except Exception:
                    pass
                self._ended.emit(reason)

    def _on_msg(self, text):
        self._print(text)

    def _on_ended(self, _reason):
        self._print(f"\n\x1b[33m{tr('ssh_ended')}\x1b[0m\n")

    def shutdown(self):
        self._gen += 1
        self._stop = True
        self._alive = False
        self._cwd_done(None)
        self._inj = None
        self._inj_quiet.stop()
        self._inj_guard.stop()
        try:
            if self._cli:
                self._cli.close()
        except Exception:
            pass

    def _send(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        if self._alive and self._chan is not None:
            try:
                self._chan.send(data)
            except Exception:
                pass

    def _reply(self, data, *a, **k):
        self._send(data)

    # ---- nhận dữ liệu ----------------------------------------------------
    # ---- đẩy prompt đẹp vào bash (không cài gì trên server) ---------------
    def _theme(self):
        t = self.s.get("prompt") or CONFIG["prompt_theme"] or PROMPT_DEFAULT
        return t if t in prompt_themes.THEMES else None

    def _on_ready(self):
        if self._inj == "wait":
            self._inj_quiet.start(1500)         # chờ shell in xong MOTD/prompt đầu

    def _inj_tick(self):
        """Shell đã im lặng một lúc -> hỏi xem có phải bash không (dòng dò bị ẩn khỏi màn hình)."""
        if self._inj != "wait" or not self._alive:
            return
        self._inj, self._mbuf = "probe", b""
        self._send(prompt_themes.probe_line())
        self._inj_guard.start(3500)

    def _inj_finish(self, rest):
        self._inj, self._mbuf = None, b""
        self._inj_guard.stop()
        self.stream.feed(b"\r\x1b[2K")            # xoá dòng prompt cũ; prompt mới sẽ được in ngay sau
        return rest

    # ---- hỏi thư mục hiện tại khi cần (prompt Tắt / shell không phải bash: không có OSC 7) -----------
    def _at_prompt(self):
        """Con trỏ đang đứng sau một prompt trống (dòng kết thúc bằng $ # % > ...)? Tránh gõ chen vào chương trình đang chạy."""
        try:
            line = self.screen.display[self.screen.cursor.y][:self.screen.cursor.x].rstrip()
        except Exception:               # noqa: BLE001
            return False
        return bool(line) and line[-1] in "$#%>❯»➜λ" and self.screen.cursor.x <= len(line) + 1

    def query_cwd(self, cb):
        """cb(đường dẫn | None). Nếu prompt đã đẩy OSC 7 thì trả ngay; nếu không thì gửi một dòng lệnh ẩn để shell in $PWD."""
        if self._cwd_seen:
            cb(self.cwd or None)
            return
        if not self._alive or self._inj is not None or self._cwd_cb is not None or not self._at_prompt():
            cb(None)
            return
        self._cwd_cb = cb
        self._inj, self._mbuf = "cwdq", b""
        self._send(b" printf '\\033]777;rt-cwd;%s\\007' \"$PWD\"\r")
        self._inj_guard.start(2000)

    def _cwd_done(self, path):
        cb, self._cwd_cb = self._cwd_cb, None
        if cb is not None:
            if path:
                self.cwd = path
            cb(path or None)

    def _inj_abort(self):
        if self._inj == "cwdq":
            self._inj_finish(b"")
            self._send("\x03")
            self._cwd_done(None)
            self.update()
            return
        if self._inj in ("probe", "load"):
            self._inj_finish(b"")
            self._send("\x03")                     # huỷ dòng dở dang, shell in lại prompt
            self.update()

    def _inj_filter(self, data):
        """Giữ lại (ẩn) mọi byte cho tới khi gặp dấu hiệu kết thúc. Trả về phần được phép hiển thị."""
        self._mbuf += data
        if len(self._mbuf) > (1 << 20):
            return self._inj_finish(b"")
        if self._inj == "probe":
            i = self._mbuf.find(b"\x1b]777;rt;")
            if i < 0:
                return b""
            j = self._mbuf.find(b"\x07", i)
            if j < 0:
                return b""
            ver, _, flag = self._mbuf[i + 9:j].decode("latin-1").partition("|")
            rest = self._mbuf[j + 1:]
            theme = self._theme()
            if theme and ver and ver != "no" and flag.strip() == "b64":
                self._inj, self._mbuf = "load", rest
                self._send(prompt_themes.inject_line(theme))
                return b""
            return self._inj_finish(rest)       # không phải bash (zsh/fish/sh...) -> giữ nguyên prompt của server
        if self._inj == "cwdq":
            m = re.search(rb"\x1b\]777;rt-cwd;(.*?)\x07", self._mbuf, re.S)
            if not m:
                return b""
            path = m.group(1).decode("utf-8", "replace")
            rest = self._mbuf[m.end():]
            self._inj_finish(b"")
            self._cwd_done(path if path.startswith("/") else None)
            return rest
        mark = b"\x1b]777;rt-done\x07"
        i = self._mbuf.find(mark)
        if i < 0:
            return b""
        return self._inj_finish(self._mbuf[i + len(mark):])

    def _scan_cwd(self, data):
        """Tách chuỗi OSC 7 (file://host/path) ra khỏi dữ liệu để biết thư mục hiện tại; xử lý cả khi bị cắt giữa hai gói."""
        buf, self._osc_hold = self._osc_hold + data, b""
        if b"\x1b" not in buf:
            return buf
        out, pos = [], 0
        for m in CWD_RE.finditer(buf):
            out.append(buf[pos:m.start()])
            pos = m.end()
            self.cwd = unquote(m.group("p").decode("utf-8", "replace"))
            self._cwd_seen = True
        rest = buf[pos:]
        i = rest.rfind(b"\x1b]7;")
        if i >= 0:                                   # chuỗi OSC 7 dở dang -> giữ lại chờ gói sau
            if len(rest) - i < 4096 and b"\x07" not in rest[i:] and b"\x1b\\" not in rest[i:]:
                self._osc_hold, rest = rest[i:], rest[:i]
        else:                                        # gói kết thúc đúng giữa "ESC ] 7 ;"
            for k in (3, 2, 1):
                if rest.endswith(b"\x1b]7;"[:k]):
                    self._osc_hold, rest = rest[-k:], rest[:-k]
                    QTimer.singleShot(80, self._flush_hold)      # không phải OSC 7 thì trả lại ngay
                    break
        out.append(rest)
        return b"".join(out)

    def _flush_hold(self):
        h = self._osc_hold
        if h and len(h) <= 3:
            self._osc_hold = b""
            self._on_rx_clean(h)

    def _on_rx(self, data):
        data = self._scan_cwd(data)
        if data:
            self._on_rx_clean(data)

    def _on_rx_clean(self, data):
        # pyte không theo dõi chế độ "application cursor keys" (DECCKM) nên tự dò
        on, off = data.rfind(b"\x1b[?1h"), data.rfind(b"\x1b[?1l")
        if on >= 0 or off >= 0:
            self._app_cursor = on > off
        on, off = data.rfind(b"\x1b[?2004h"), data.rfind(b"\x1b[?2004l")     # bracketed paste (zsh/Oh My Zsh bật sẵn)
        if on >= 0 or off >= 0:
            self._bracketed = on > off
        if self._inj in ("probe", "load", "cwdq"):
            data = self._inj_filter(data)
            if not data:
                return
        elif self._inj == "wait":
            self._inj_quiet.start(400)
        before = len(self.screen.history)
        try:
            self.stream.feed(data)
        except Exception:
            pass
        added = len(self.screen.history) - before
        if self.offset > 0 and added > 0:
            self.offset = min(self.offset + added, len(self.screen.history))
        self.update()

    # ---- kích thước (fit to window) -------------------------------------
    def resizeEvent(self, e):
        cols = max(2, int(self.width() / self.cw))
        rows = max(1, int(self.height() / self.chh))
        if cols != self.screen.columns or rows != self.screen.lines:
            self.screen.resize(lines=rows, columns=cols)
            self.offset = min(self.offset, len(self.screen.history))
            if self._alive and self._chan is not None:
                try:
                    self._chan.resize_pty(width=cols, height=rows)
                except Exception:
                    pass
        super().resizeEvent(e)

    # ---- vẽ -------------------------------------------------------------
    def _color(self, name, default):
        if name == "default" or not name:
            return default
        c = self._colors.get(name)
        if c is None:
            if name in ANSI:
                c = QColor(ANSI[name])
            elif len(name) == 6:
                c = QColor("#" + name)
            else:
                c = default
            self._colors[name] = c
        return c

    def _row(self, idx):
        hist = self.screen.history
        nh = len(hist)
        return hist[idx] if idx < nh else self.screen.buffer[idx - nh]

    def _view_start(self):
        return len(self.screen.history) - self.offset

    def _draw_powerline(self, p, ch, px, py, color):
        """Vẽ ký tự phân cách powerline (tam giác đặc / mũi tên rỗng, hướng phải / trái) đúng ô."""
        w, h = self.cw, self.chh
        p.setRenderHint(QPainter.Antialiasing, True)
        right = ch in ("", "")
        a, b, c = ((px, py), (px + w, py + h / 2), (px, py + h)) if right else \
                  ((px + w, py), (px, py + h / 2), (px + w, py + h))
        if ch in ("", ""):
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(*a), QPointF(*b), QPointF(*c)]))
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color, max(1.0, w / 8.0)))
            p.drawPolyline(QPolygonF([QPointF(*a), QPointF(*b), QPointF(*c)]))
        p.setRenderHint(QPainter.Antialiasing, False)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), TERM_BG)
        scr = self.screen
        cw, chh = self.cw, self.chh
        start = self._view_start()
        sel = self._sel_range()
        for r in range(scr.lines):
            idx = start + r
            row = self._row(idx)
            y = r * chh
            runs = []   # (x, text, fg, bg, bold, underline)
            cur = None
            for x in range(scr.columns):
                ch = row.get(x)
                if ch is None:
                    data, fg, bg, bold, ul, rev = " ", "default", "default", False, False, False
                else:
                    data = ch.data
                    fg, bg = ch.fg, ch.bg
                    bold, ul, rev = ch.bold, ch.underscore, ch.reverse
                fgc = self._color(fg, TERM_FG)
                bgc = self._color(bg, TERM_BG)
                if rev:
                    fgc, bgc = bgc, fgc
                if sel and sel[0] <= (idx, x) <= sel[1]:
                    bgc = SEL_BG
                key = (fgc.rgb(), bgc.rgb(), bold, ul)
                simple = len(data) == 1 and ord(data) < 0x1100
                if data == "":
                    cur = None
                    runs.append((x, "", fgc, bgc, bold, ul, 1))
                    continue
                if simple and cur is not None and cur[0] == key and \
                        cur[1] + cur[2] == x:
                    # nối vào run hiện tại
                    run = runs[-1]
                    runs[-1] = (run[0], run[1] + data, fgc, bgc, bold, ul, run[6] + 1)
                    cur = (key, cur[1], cur[2] + 1)
                else:
                    runs.append((x, data, fgc, bgc, bold, ul, 1))
                    cur = (key, x, 1) if simple else None
            for (x, text, fgc, bgc, bold, ul, ncell) in runs:
                px = x * cw
                if bgc != TERM_BG:
                    p.fillRect(QRectF(px, y, ncell * cw + 0.5, chh), bgc)
                if text.strip(" ") == "" and not ul:
                    continue
                if text in PL_SEPARATORS:
                    self._draw_powerline(p, text, px, y, fgc)
                    continue
                text = PL_TEXT.get(text, text)
                p.setFont(self.font_b if bold else self.font_n)
                p.setPen(fgc)
                p.drawText(QPointFromXY(px, y + self.asc), text)
                if ul:
                    p.drawLine(int(px), int(y + chh - 2), int(px + ncell * cw), int(y + chh - 2))
        # con trỏ
        if self.offset == 0 and not scr.cursor.hidden:
            cx, cy = scr.cursor.x * cw, scr.cursor.y * chh
            if self.hasFocus():
                p.fillRect(QRectF(cx, cy, cw, chh), QColor(TERM_FG.red(), TERM_FG.green(), TERM_FG.blue(), 170))
            else:
                p.setPen(QPen(TERM_FG))
                p.drawRect(QRectF(cx, cy, cw - 1, chh - 1))
        p.end()

    # ---- chọn / copy / paste --------------------------------------------
    def _cell_at(self, pos):
        r = max(0, min(self.screen.lines - 1, int(pos.y() / self.chh)))
        c = max(0, min(self.screen.columns - 1, int(pos.x() / self.cw)))
        return (self._view_start() + r, c)

    def _sel_range(self):
        if self.sel_a is None or self.sel_b is None or self.sel_a == self.sel_b:
            return None
        return (min(self.sel_a, self.sel_b), max(self.sel_a, self.sel_b))

    def selected_text(self):
        rng = self._sel_range()
        if not rng:
            return ""
        (r0, c0), (r1, c1) = rng
        lines = []
        for idx in range(r0, r1 + 1):
            row = self._row(idx)
            a = c0 if idx == r0 else 0
            b = c1 if idx == r1 else self.screen.columns - 1
            txt = "".join((row.get(x).data if row.get(x) else " ") for x in range(a, b + 1))
            lines.append(txt.rstrip())
        return "\n".join(lines)

    def copy_selection(self):
        t = self.selected_text()
        if t:
            QGuiApplication.clipboard().setText(t)

    def paste(self):
        t = QGuiApplication.clipboard().text()
        if t:
            payload = t.replace("\r\n", "\n").replace("\n", "\r")
            if self._bracketed:      # shell nhận biết đây là nội dung dán, không tự chạy từng dòng
                payload = "\x1b[200~" + payload.replace("\x1b[201~", "") + "\x1b[201~"
            self._send(payload)

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.LeftButton:
            self.sel_a = self.sel_b = self._cell_at(e.pos())
            self.update()
        elif e.button() == Qt.RightButton:
            if self._sel_range():
                self.copy_selection()
                self.sel_a = self.sel_b = None
                self.update()
            else:
                self.paste()
        elif e.button() == Qt.MiddleButton:
            self.paste()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton and self.sel_a is not None:
            self.sel_b = self._cell_at(e.pos())
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._sel_range():
            self.copy_selection()      # chọn xong là copy (kiểu PuTTY)

    def wheelEvent(self, e):
        steps = int(e.angleDelta().y() / 40)
        if steps:
            self.offset = max(0, min(len(self.screen.history), self.offset + steps))
            self.update()

    # ---- bàn phím -------------------------------------------------------
    def focusNextPrevChild(self, nxt):
        return False

    def focusInEvent(self, e):
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        k = e.key()
        m = e.modifiers()
        ctrl = bool(m & Qt.ControlModifier)
        shift = bool(m & Qt.ShiftModifier)
        alt = bool(m & Qt.AltModifier)

        if ctrl and shift and k == Qt.Key_C:
            self.copy_selection()
            return
        if (ctrl and shift and k == Qt.Key_V) or (shift and k == Qt.Key_Insert):
            self.paste()
            return
        if shift and k in (Qt.Key_PageUp, Qt.Key_PageDown):
            page = max(1, self.screen.lines - 1)
            d = page if k == Qt.Key_PageUp else -page
            self.offset = max(0, min(len(self.screen.history), self.offset + d))
            self.update()
            return
        if not self._alive:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self.connect_ssh()
            return
        if k in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta,
                 Qt.Key_CapsLock, Qt.Key_AltGr):
            return
        if self.offset:
            self.offset = 0
            self.update()
        self.sel_a = self.sel_b = None

        mod = 1 + (1 if shift else 0) + (2 if alt else 0) + (4 if ctrl else 0)
        app = self._app_cursor
        if k in SS3:
            c = SS3[k]
            if mod > 1:
                self._send(f"\x1b[1;{mod}{c}")
            else:
                self._send(("\x1bO" if app else "\x1b[") + c)
            return
        if k in TILDE:
            n = TILDE[k]
            self._send(f"\x1b[{n};{mod}~" if mod > 1 else f"\x1b[{n}~")
            return
        if k in FKEYS:
            c = FKEYS[k]
            self._send(f"\x1b[1;{mod}{c}" if mod > 1 else f"\x1bO{c}")
            return
        if k == Qt.Key_Backtab:
            self._send("\x1b[Z")
            return
        if k == Qt.Key_Backspace:
            self._send("\x1b\x7f" if alt else "\x7f")
            return
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self._send("\x1b\r" if alt else "\r")
            return
        if k == Qt.Key_Tab:
            self._send("\t")
            return
        if k == Qt.Key_Escape:
            self._send("\x1b")
            return
        if ctrl and not alt and (0x40 <= k <= 0x5F):      # Ctrl+@, A..Z, [ \ ] ^ _  -> mã điều khiển
            self._send(chr(k - 0x40))
            return
        if ctrl and not alt and k == Qt.Key_Space:
            self._send("\x00")
            return
        text = e.text()
        if text:
            self._send(("\x1b" + text) if alt and not ctrl else text)

    def inputMethodEvent(self, e):
        s = e.commitString()
        if s and self._alive:
            if self.offset:
                self.offset = 0
                self.update()
            self._send(s)
        e.accept()

    def inputMethodQuery(self, q):
        if q == Qt.ImCursorRectangle:
            from PyQt5.QtCore import QRect
            return QRect(int(self.screen.cursor.x * self.cw),
                         int(self.screen.cursor.y * self.chh),
                         int(self.cw), int(self.chh))
        if q == Qt.ImEnabled:
            return True
        return super().inputMethodQuery(q)


def QPointFromXY(x, y):
    from PyQt5.QtCore import QPointF
    return QPointF(x, y)


# --------------------------------------------------------------------------
# RDP (control RDP gốc của Windows)
# --------------------------------------------------------------------------
RDP_ADV = ["AdvancedSettings9", "AdvancedSettings8", "AdvancedSettings7",
           "AdvancedSettings6", "AdvancedSettings5", "AdvancedSettings4",
           "AdvancedSettings3", "AdvancedSettings2", "AdvancedSettings"]


class RdpWidget(QWidget):
    close_requested = pyqtSignal()

    def restyle(self):
        self.msg_page.setStyleSheet(f"QWidget#msgpage {{ background:{C_TAB_SEL}; }}")

    def __init__(self, session, password):
        super().__init__()
        self.s = session
        self.password = password or ""
        self.ax = None
        self.adv = None
        self._seen_active = False
        self._since = 0
        self._started = False

        self.stack = QStackedLayout(self)
        self.stack.setContentsMargins(0, 0, 0, 0)

        # trang thông báo (hiện khi lỗi / mất kết nối)
        self.msg_page = QWidget()
        self.msg_page.setObjectName("msgpage")
        self.msg_page.setStyleSheet(f"QWidget#msgpage {{ background:{C_TAB_SEL}; }}")
        ml = QVBoxLayout(self.msg_page)
        ml.addStretch(1)
        self.msg = QLabel("")
        self.msg.setAlignment(Qt.AlignCenter)
        self.msg.setWordWrap(True)
        ml.addWidget(self.msg)
        self.diag = QPlainTextEdit()
        self.diag.setReadOnly(True)
        self.diag.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.diag.setMaximumHeight(300)
        self.diag.setVisible(False)
        ml.addWidget(self.diag)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_re = QPushButton(tr("rdp_reconnect"))
        self.b_re.setObjectName("primary")
        self.b_re.clicked.connect(self.reconnect)
        b_close = QPushButton(tr("close_tab"))
        b_close.clicked.connect(self.close_requested.emit)
        self.b_copy = QPushButton(tr("copy"))
        self.b_copy.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(self.diag.toPlainText()))
        self.b_copy.setVisible(False)
        row.addWidget(self.b_re)
        row.addWidget(self.b_copy)
        row.addWidget(b_close)
        row.addStretch(1)
        ml.addLayout(row)
        ml.addStretch(1)
        self.stack.addWidget(self.msg_page)

        self.poll = QTimer(self)
        self.poll.timeout.connect(self._poll)
        self.resize_timer = QTimer(self)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.timeout.connect(self._apply_size)

        if not IS_WIN or QAxWidget is None:
            self._show_msg(tr("rdp_win_only"), False)
            return
        self._init_control()

    def _init_control(self):
        """Tạo control RDP (CLSID/ProgID/đường dẫn DLL lấy từ Cài đặt hoặc dòng lệnh)."""
        ax, report = rdp_ctrl.create_control(QAxWidget, CONFIG["rdp_control"],
                                             CONFIG["rdp_dll"], LANG)
        if ax is None:
            self._show_msg(tr("rdp_no_ctrl"), True)
            self.diag.setPlainText(report)
            self.diag.setVisible(True)
            self.b_copy.setVisible(True)
            return
        self.ax = ax
        self.stack.addWidget(self.ax)
        self.stack.setCurrentWidget(self.ax)
        for name in RDP_ADV:
            sub = self.ax.querySubObject(name)
            if sub is not None:
                self.adv = sub
                break
        for sig in ("OnDisconnected", "OnFatalError"):
            try:
                getattr(self.ax, sig).connect(self._on_event)
            except Exception:
                pass
        self.poll.start(700)
        self.set_winkeys_remote(getattr(self, "_winkeys", False))
        QTimer.singleShot(250, self.start)

    # ---- helpers --------------------------------------------------------
    def _show_msg(self, text, can_retry=True):
        self.msg.setText(f"<span style='font-size:15px'>{text}</span>")
        self.b_re.setText(tr("rdp_reconnect") if self.ax is not None else tr("retry"))
        self.b_re.setVisible(can_retry)
        self.diag.setVisible(False)
        self.b_copy.setVisible(False)
        self.stack.setCurrentWidget(self.msg_page)

    def focus_in(self):
        if self.ax is not None and self.stack.currentWidget() is self.ax:
            self.ax.setFocus()

    def set_winkeys_remote(self, on):
        """Toàn màn hình: gửi tổ hợp phím Windows (Alt+Tab, Win...) sang máy từ xa (KeyboardHookMode 1);
        thoát toàn màn hình: giữ ở máy này (0)."""
        self._winkeys = bool(on)
        if self.ax is None:
            return
        for name in ("SecuredSettings3", "SecuredSettings2", "SecuredSettings"):
            sub = self.ax.querySubObject(name)
            if sub is not None:
                self._set(sub, "KeyboardHookMode", 1 if on else 0)
                break

    def _phys_size(self):
        dpr = self.devicePixelRatioF()
        w = int(self.width() * dpr)
        h = int(self.height() * dpr)
        return max(200, w - (w % 2)), max(200, h), dpr

    def _set(self, obj, name, value):
        try:
            return obj.setProperty(name, value)
        except Exception:
            return False

    # ---- kết nối --------------------------------------------------------
    def start(self):
        if self.ax is None:
            return
        if self.width() < 200 or self.height() < 150:
            QTimer.singleShot(200, self.start)
            return
        self._started = True
        self._configure()
        self._since = 0
        self._seen_active = False
        self.stack.setCurrentWidget(self.ax)
        self.ax.dynamicCall("Connect()")
        self.ax.setFocus()

    def _configure(self):
        ax, adv = self.ax, self.adv
        user = self.s.get("user") or ""
        domain = ""
        if "\\" in user:
            domain, user = user.split("\\", 1)
        w, h, _ = self._phys_size()
        self._set(ax, "Server", self.s["host"])
        self._set(ax, "UserName", user)
        if domain:
            self._set(ax, "Domain", domain)
        self._set(ax, "DesktopWidth", w)
        self._set(ax, "DesktopHeight", h)
        self._set(ax, "ColorDepth", 32)
        if adv is not None:
            self._set(adv, "RDPPort", int(self.s["port"]))
            if self.password:
                self._set(adv, "ClearTextPassword", self.password)
            self._set(adv, "EnableCredSspSupport", True)
            self._set(adv, "AuthenticationLevel", 0)   # không chặn khi cert tự ký
            self._set(adv, "SmartSizing", True)        # co giãn khi đang kéo cửa sổ
            self._set(adv, "Compress", 1)
            self._set(adv, "BitmapPeristence", 1)
            self._set(adv, "allowBackgroundInput", 1)
        if self.s.get("rdp"):
            self._apply_rdp_file(self.s["rdp"])

    def _sub(self, *names):
        for n in names:
            sub = self.ax.querySubObject(n)
            if sub is not None:
                return sub
        return None

    def _apply_rdp_file(self, r):
        """Áp các tuỳ chọn có trong file .rdp (CyberArk PSM: alternate shell, gateway, load balance...)."""
        adv = self.adv
        sec = self._sub("SecuredSettings3", "SecuredSettings2", "SecuredSettings")
        if sec is not None:
            if r.get("alternate shell"):
                self._set(sec, "StartProgram", r["alternate shell"])
            if r.get("shell working directory"):
                self._set(sec, "WorkDir", r["shell working directory"])
        if adv is not None:
            if "authentication level" in r:
                self._set(adv, "AuthenticationLevel", int(r["authentication level"]))
            if "enablecredsspsupport" in r:
                self._set(adv, "EnableCredSspSupport", bool(r["enablecredsspsupport"]))
            if "negotiate security layer" in r:
                self._set(adv, "NegotiateSecurityLayer", bool(r["negotiate security layer"]))
            if r.get("loadbalanceinfo"):
                self._set(adv, "LoadBalanceInfo", r["loadbalanceinfo"])
            for key, prop in (("redirectclipboard", "RedirectClipboard"), ("redirectdrives", "RedirectDrives"),
                              ("redirectprinters", "RedirectPrinters"), ("redirectsmartcards", "RedirectSmartCards")):
                if key in r:
                    self._set(adv, prop, bool(r[key]))
        if r.get("gatewayhostname"):
            tr_ = self._sub("TransportSettings3", "TransportSettings2", "TransportSettings")
            if tr_ is not None:
                self._set(tr_, "GatewayHostname", r["gatewayhostname"])
                self._set(tr_, "GatewayUsageMethod", int(r.get("gatewayusagemethod", 1)))
                self._set(tr_, "GatewayProfileUsageMethod", int(r.get("gatewayprofileusagemethod", 1)))
                self._set(tr_, "GatewayCredsSource", int(r.get("gatewaycredentialssource", 4)))

    def reconnect(self):
        if self.ax is None:
            if IS_WIN and QAxWidget is not None:       # tạo control thất bại trước đó -> thử lại
                self._init_control()
            return
        try:
            self.ax.dynamicCall("Disconnect()")
        except Exception:
            pass
        QTimer.singleShot(300, self.start)

    # ---- trạng thái -----------------------------------------------------
    def _state(self):
        try:
            v = self.ax.property("Connected")
            return int(v) if v is not None else 0
        except Exception:
            return 0

    def _poll(self):
        if not self._started or self.stack.currentWidget() is self.msg_page:
            return
        st = self._state()
        self._since += 0.7
        if st != 0:
            self._seen_active = True
        elif self._seen_active or self._since > 12:
            self._seen_active = False
            self._show_msg(tr("rdp_disc", self.s["host"]))

    def _on_event(self, *args):
        reason = args[0] if args else 0
        desc = ""
        try:
            desc = self.ax.dynamicCall("GetErrorDescription(uint,uint)", int(reason), 0)
        except Exception:
            pass
        if self.stack.currentWidget() is not self.msg_page:
            txt = tr("rdp_disc", self.s["host"])
            if desc:
                txt += f"<br><br>{desc}"
            self._show_msg(txt)

    # ---- fit to window --------------------------------------------------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.ax is not None and self._started:
            self.resize_timer.start(250)

    def _apply_size(self):
        if self.ax is None or self._state() != 1:
            return
        w, h, dpr = self._phys_size()
        scale = int(min(500, max(100, round(dpr * 100))))
        # đổi độ phân giải phiên thật sự (Windows 8.1+/Server 2012 R2+);
        # nếu máy đích không hỗ trợ thì SmartSizing vẫn co giãn cho vừa khung.
        self.ax.dynamicCall("UpdateSessionDisplaySettings(uint,uint,uint,uint,uint,uint,uint)",
                            w, h, 0, 0, 0, scale, 100)

    def shutdown(self):
        if self.ax is not None:
            try:
                self.poll.stop()
                if self._state() != 0:
                    self.ax.dynamicCall("Disconnect()")
            except Exception:
                pass


# --------------------------------------------------------------------------
# Cửa sổ chính
# --------------------------------------------------------------------------
class DragArea(QWidget):
    """Vùng trống trên thanh tab: kéo để di chuyển, nhấp đúp để phóng to.
    (Khi dùng khung gốc Windows, việc kéo/nhấp đúp do Windows xử lý qua WM_NCHITTEST = HTCAPTION.)"""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            h = self.win.windowHandle()
            if h is not None:
                h.startSystemMove()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.win.toggle_max()

    def contextMenuEvent(self, e):
        self.win.show_window_menu(e.globalPos())


class PlusButton(QToolButton):
    """Nút tab mới: hình tròn, dấu + tự vẽ bằng hai nét thẳng nên luôn nằm đúng tâm (không phụ thuộc font)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("plus")
        self.setFixedSize(30, 30)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(P["tb_ink"]), 1.8)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        c = self.rect().center()
        cx, cy = self.width() / 2.0, self.height() / 2.0
        p.drawLine(QPointF(cx - 6, cy), QPointF(cx + 6, cy))
        p.drawLine(QPointF(cx, cy - 6), QPointF(cx, cy + 6))


class TabBar(QTabBar):
    detach_requested = pyqtSignal(int, bool)        # chỉ số tab, chuột còn đang giữ

    def __init__(self):
        super().__init__()
        self._press = -1
        self._hover = -1
        self.kind_of = lambda i: ""         # MainWindow gán: chỉ số tab -> "rdp" | "ssh" | "sftp" | ""
        self.setMouseTracking(True)
        self.currentChanged.connect(self._relayout)

    # ---- vẽ tab: nền bo 10px, màu riêng theo loại kết nối --------------------------------
    def refresh_colors(self):
        for i in range(self.count()):
            btn = self.tabButton(i, QTabBar.RightSide)
            if btn is not None:
                pal = theme.tab_palette(P, TAB_KIND_COLORS.get(self.kind_of(i), ""))
                col = pal["sel_text"] if i == self.currentIndex() else pal["text"]
                btn.setStyleSheet(f"color:{col};")
        self.update()

    def tabInserted(self, i):
        super().tabInserted(i)
        QTimer.singleShot(0, self.refresh_colors)

    def leaveEvent(self, e):
        self._hover = -1
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(P["tb"]))
        cur = self.currentIndex()
        fm = self.fontMetrics()
        for i in range(self.count()):
            r = self.tabRect(i)
            if not r.isValid():
                continue
            vis = QRectF(r.x(), r.y() + 4, r.width() - 4, 30)
            pal = theme.tab_palette(P, TAB_KIND_COLORS.get(self.kind_of(i), ""))
            sel = i == cur
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal["sel"] if sel else pal["hover"] if i == self._hover else pal["bg"]))
            p.drawRoundedRect(vis, 10, 10)
            right = vis.right() - 10
            btn = self.tabButton(i, QTabBar.RightSide)
            if btn is not None and btn.isVisible():
                right = min(right, btn.geometry().left() - 4)
            tr_ = QRectF(vis.left() + 10, vis.top(), max(0.0, right - vis.left() - 10), vis.height())
            p.setPen(QColor(pal["sel_text"] if sel else pal["text"]))
            p.drawText(tr_, Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(self.tabText(i), Qt.ElideRight, int(tr_.width())))

    TAB_W, TAB_MIN = 150, 70            # độ rộng tab không chọn (bằng nhau) / tối thiểu khi chật

    def _natural(self, i):
        """Độ rộng đủ hiện trọn tên (chữ đậm) + nút đóng."""
        sz = super().tabSizeHint(i)
        return sz.width() + 4, sz

    def tabSizeHint(self, i):
        # tab đang chọn: rộng vừa đủ hiện trọn tên; các tab còn lại: bằng nhau (co lại khi chật)
        n = self.count()
        cur = self.currentIndex()
        w_cur, sz = self._natural(cur) if 0 <= cur < n else (self.TAB_W, super().tabSizeHint(i))
        w_cur = max(w_cur, self.TAB_W)
        if i == cur:
            w = w_cur
        else:
            others = max(1, n - 1)
            room = self.window().width() - 230 - w_cur    # chừa chỗ cho nút + và các nút cửa sổ
            w = max(self.TAB_MIN, min(self.TAB_W, room // others))
        sz.setWidth(w)
        return sz

    def _relayout(self, *_):
        self.setElideMode(Qt.ElideRight)                 # buộc QTabBar tính lại kích thước tab

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._relayout)

    def mousePressEvent(self, e):
        self._press = self.tabAt(e.pos()) if e.button() == Qt.LeftButton else -1
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        h = self.tabAt(e.pos())
        if h != self._hover:
            self._hover = h
            self.update()
        # kéo tab ra xa khỏi hàng tab (lên/xuống) -> tách thành cửa sổ riêng
        if (e.buttons() & Qt.LeftButton) and self._press >= 0 and self.count() > 1 \
                and (e.pos().y() < -26 or e.pos().y() > self.height() + 26):
            self._press = -1
            idx = self.currentIndex()
            held = bool(QApplication.mouseButtons() & Qt.LeftButton)
            rel = QMouseEvent(QEvent.MouseButtonRelease, QPointF(e.pos()), Qt.LeftButton,
                              Qt.NoButton, e.modifiers())
            QTabBar.mouseReleaseEvent(self, rel)            # kết thúc thao tác kéo sắp xếp của QTabBar
            QTimer.singleShot(0, lambda: self.detach_requested.emit(idx, held))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = -1
        if e.button() == Qt.MiddleButton:
            i = self.tabAt(e.pos())
            if i >= 0:
                self.tabCloseRequested.emit(i)
                return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.tabAt(e.pos()) < 0:
            self.window().toggle_max()
        else:
            super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        i = self.tabAt(e.pos())
        if i >= 0:
            self.window().show_tab_menu(i, e.globalPos())
        else:
            self.window().show_window_menu(e.globalPos())


SNAP_ORDER = ("left", "right", "top", "bottom", "tl", "tr", "bl", "br", "l3", "c3", "r3", "l23", "r23")
SNAP_FRAC = {            # (x, y, rộng, cao) theo tỉ lệ vùng làm việc của màn hình
    "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
    "tl": (0, 0, .5, .5), "tr": (.5, 0, .5, .5), "bl": (0, .5, .5, .5), "br": (.5, .5, .5, .5),
    "l3": (0, 0, 1 / 3, 1), "c3": (1 / 3, 0, 1 / 3, 1), "r3": (2 / 3, 0, 1 / 3, 1),
    "l23": (0, 0, 2 / 3, 1), "r23": (1 / 3, 0, 2 / 3, 1)}


def snap_rect(avail, layout):
    """QRect của bố cục chia màn hình trong vùng làm việc `avail` (các ô liền kề khớp nhau đến từng pixel)."""
    fx, fy, fw, fh = SNAP_FRAC[layout]
    x, y, w, h = avail.x(), avail.y(), avail.width(), avail.height()
    l, r = x + round(fx * w), x + round((fx + fw) * w)
    t, b = y + round(fy * h), y + round((fy + fh) * h)
    return QRect(l, t, r - l, b - t)


class MainWindow(QWidget):
    BORDER = 4          # lề mỏng quanh vùng remote: chỗ kéo đổi kích thước + tránh bo góc cắt vào nội dung
    BAR_H = 38
    EDGE = 6            # độ dày vùng kéo đổi kích thước (khung gốc)

    def __init__(self, store=None, home=True):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("RemoteTabs " + APP_VERSION)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window |
                            Qt.WindowMinMaxButtonsHint)
        self.resize(1280, 780)
        self.setMinimumSize(520, 320)
        self.setAcceptDrops(True)
        if store is None:
            store = SessionStore(DATA_FILE)
            set_lang(store.lang)
            refresh_config(store.settings)
            apply_theme(store.settings.get("theme") or "dark", store.settings.get("tabbar_color") or "",
                        {k: store.settings.get("tabc_" + k, "") for k in TAB_KINDS})
        self.store = store
        self.pages = {}
        self._next_id = 1
        self._graveyard = []
        self._dwm_done = False
        self._native = IS_WIN and not CLASSIC_FRAME      # khung gốc Windows: Snap Layouts, Win+←/→...
        self._fs_was_max = False
        WINDOWS.append(self)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("bar")
        bar.setFixedHeight(self.BAR_H)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 0, 0, 0)
        bl.setSpacing(0)

        self.tabbar = TabBar()
        self.tabbar.kind_of = self._kind_of
        self.tabbar.setTabsClosable(False)      # nút đóng tự vẽ (xem _add_page)
        self.tabbar.setMovable(True)
        self.tabbar.setExpanding(False)
        self.tabbar.setDrawBase(False)
        self.tabbar.setElideMode(Qt.ElideRight)
        self.tabbar.setUsesScrollButtons(True)
        self.tabbar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.tabbar.currentChanged.connect(self._tab_changed)
        self.tabbar.tabCloseRequested.connect(self._close_index)
        self.tabbar.detach_requested.connect(self._detach_index)
        bl.addWidget(self.tabbar)

        self.btn_new = PlusButton()
        self.btn_new.setToolTip(tr("new_tab_tip"))
        self.btn_new.clicked.connect(lambda: self.new_tab())
        bl.addSpacing(4)
        bl.addWidget(self.btn_new, 0, Qt.AlignVCenter)

        bl.addWidget(DragArea(self), 1)

        self.btn_full = self._wbtn("⛶", "full")
        self.btn_min = self._wbtn("—", "min")
        self.btn_max = self._wbtn("☐", "max")
        self.btn_close = self._wbtn("✕", "close")
        self.btn_full.clicked.connect(self.toggle_fullscreen)
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max.clicked.connect(self.toggle_max)
        self.btn_close.clicked.connect(self.close)
        self.btn_full.setToolTip(tr("win_full"))
        for b in (self.btn_full, self.btn_min, self.btn_max, self.btn_close):
            bl.addWidget(b)
        root.addWidget(bar)

        self.stack = QStackedWidget()
        b = self.BORDER
        wrap = QHBoxLayout()
        wrap.setContentsMargins(b, 0, b, b)
        wrap.addWidget(self.stack)
        root.addLayout(wrap, 1)

        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)
        for key, lay in (("Ctrl+Alt+Left", "left"), ("Ctrl+Alt+Right", "right"),
                         ("Ctrl+Alt+Up", "max"), ("Ctrl+Alt+Down", "restore")):
            QShortcut(QKeySequence(key), self, activated=lambda l=lay: self.snap_to(l))

        if home:
            self.new_tab()

    def _wbtn(self, text, name):
        b = QToolButton()
        b.setObjectName(name)
        b.setText(text)
        b.setFixedSize(46, self.BAR_H)
        return b

    # ---- quản lý tab ----------------------------------------------------
    def _add_page(self, widget, title):
        pid = self._next_id
        self._next_id += 1
        self.pages[pid] = widget
        self.stack.addWidget(widget)
        i = self.tabbar.addTab(title)
        self.tabbar.setTabData(i, pid)
        btn = QToolButton()
        btn.setObjectName("tabclose")
        btn.setText("✕")
        btn.setFixedSize(18, 18)
        btn.setToolTip(tr("close_tab"))
        btn.clicked.connect(lambda _=False, p=pid: self._close_pid(p))
        self.tabbar.setTabButton(i, QTabBar.RightSide, btn)
        self.tabbar.setCurrentIndex(i)
        return pid

    def _wire(self, widget, pid):
        """Nối tín hiệu của trang với cửa sổ này (gọi cả khi trang được chuyển từ cửa sổ khác sang)."""
        if isinstance(widget, NewTabPage):
            for sig in (widget.connect_requested, widget.sftp_requested, widget.data_changed,
                        widget.language_changed, widget.settings_requested, widget.rdp_file_requested):
                try:
                    sig.disconnect()
                except TypeError:
                    pass
            widget.connect_requested.connect(lambda s, p=pid: self._open_session(p, s))
            widget.sftp_requested.connect(lambda s, p=pid: self._open_sftp(p, s))
            widget.data_changed.connect(refresh_all_homes)
            widget.language_changed.connect(self.set_language)
            widget.settings_requested.connect(self.open_settings)
            widget.rdp_file_requested.connect(lambda path, p=pid: self.open_rdp_file(path, p))
        else:
            try:
                widget.close_requested.disconnect()
            except TypeError:
                pass
            widget.close_requested.connect(lambda p=pid: self._close_pid(p))

    def new_tab(self):
        page = NewTabPage(self.store)
        pid = self._add_page(page, tr("home"))
        self._wire(page, pid)
        return pid

    def open_rdp_file(self, path, pid=None):
        """Mở file .rdp (CyberArk/mstsc...) thành một tab RDP: dùng tab Trang chủ đang chọn, nếu không có thì mở tab mới."""
        try:
            s = rdpfile.load_session(path)
        except ValueError:
            QMessageBox.warning(self, "RemoteTabs", tr("rdp_file_nohost"))
            return
        except OSError as e:
            QMessageBox.warning(self, "RemoteTabs", tr("rdp_file_bad", path, e))
            return
        if pid is None or pid not in self.pages:
            cur = self.tabbar.tabData(self.tabbar.currentIndex()) if self.tabbar.count() else None
            pid = cur if isinstance(self.pages.get(cur), NewTabPage) else self.new_tab()
        self._open_session(pid, s)

    # ---- kéo thả file .rdp vào cửa sổ ----------------------------------------
    def dragEnterEvent(self, e):
        if rdp_urls(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        for f in rdp_urls(e.mimeData()):
            self.open_rdp_file(f)
        e.acceptProposedAction()

    def open_settings(self):
        SettingsDialog(self, self.store).exec_()

    def _refresh_homes(self):
        refresh_all_homes()

    def set_language(self, code):
        set_lang(code)
        self.store.lang = code
        self.store.save()
        for w in list(WINDOWS):
            w._retranslate()

    def _restyle(self):
        """Áp lại màu sau khi đổi giao diện sáng/tối."""
        self.setStyleSheet("")
        for w in self.pages.values():
            if isinstance(w, NewTabPage):
                w.retranslate()
            elif hasattr(w, "restyle"):
                w.restyle()
            w.update()
        self.tabbar.refresh_colors()
        self.update()
        self.repaint()

    def _retranslate(self):
        self.btn_new.setToolTip(tr("new_tab_tip"))
        self.btn_full.setToolTip(tr("win_full_exit") if self.isFullScreen() else tr("win_full"))
        for pid, w in self.pages.items():
            i = self._index_of(pid)
            if i >= 0:
                btn = self.tabbar.tabButton(i, QTabBar.RightSide)
                if btn is not None:
                    btn.setToolTip(tr("close_tab"))
                if isinstance(w, NewTabPage):
                    self.tabbar.setTabText(i, tr("home"))
            if isinstance(w, NewTabPage):
                w.retranslate()

    def _kind_of(self, i):
        w = self.pages.get(self.tabbar.tabData(i))
        if isinstance(w, RdpWidget):
            return "rdp"
        if isinstance(w, SshTerminal):
            return "ssh"
        if isinstance(w, sftp_tab.SftpWidget):
            return "sftp"
        return ""

    def _index_of(self, pid):
        for i in range(self.tabbar.count()):
            if self.tabbar.tabData(i) == pid:
                return i
        return -1

    def _tab_changed(self, i):
        if i < 0:
            return
        w = self.pages.get(self.tabbar.tabData(i))
        if w is not None:
            self.stack.setCurrentWidget(w)
            QTimer.singleShot(0, w.focus_in)

    def _ask_pwd(self, s):
        """Mật khẩu đã lưu, hoặc hỏi người dùng. Trả về (ok, mật khẩu)."""
        pwd = unprotect(s["pwd"]) if s.get("pwd") else None
        if s.get("keyfile") and pwd is None:
            try:
                if not sshcompat.key_encrypted(s["keyfile"]):
                    return True, ""                 # key không có passphrase: không cần hỏi gì
            except paramiko.SSHException as e:
                QMessageBox.warning(self, "RemoteTabs", str(e))
                return False, None
        if pwd is None:
            dlg = PasswordDialog(self, s)
            if not dlg.exec_():
                return False, None
            pwd = dlg.pwd.text()
            if dlg.save.isChecked() and pwd and not s.get("transient"):
                enc = protect(pwd)
                if enc:
                    self.store.update(s["id"], pwd=enc)
                    refresh_all_homes()
        return True, pwd

    def _install(self, pid, widget, title, tip):
        """Thay trang tab pid (Trang chủ) bằng widget."""
        widget.close_requested.connect(lambda p=pid: self._close_pid(p))
        i = self._index_of(pid)
        if i < 0:
            return
        old = self.pages[pid]
        self.pages[pid] = widget
        self.stack.addWidget(widget)
        self.stack.setCurrentWidget(widget)
        self.stack.removeWidget(old)
        old.setParent(None)
        old.deleteLater()
        self._sync_winkeys()
        self.tabbar.setTabText(i, title)
        self.tabbar.setTabToolTip(i, tip)
        self.tabbar.refresh_colors()
        QTimer.singleShot(0, widget.focus_in)

    def _open_session(self, pid, s):
        if s["proto"] == "ssh" and s.get("kind") in ("ftp", "ftps"):
            self._open_ftp(pid, s)
            return
        ok, pwd = self._ask_pwd(s)
        if not ok:
            return
        widget = RdpWidget(s, pwd) if s["proto"] == "rdp" else SshTerminal(s, pwd)
        self._install(pid, widget, session_title(s),
                      f'{s["proto"].upper()}  {s.get("user") or "?"}@{s["host"]}:{s["port"]}')

    def _open_ftp(self, pid, s):
        """Phiên khai báo kiểu FTP/FTPS: bấm vào là mở thẳng tab FTP (không có terminal). Để trống user = ẩn danh."""
        kind = s["kind"]
        if s.get("user") and s.get("user").lower() != "anonymous":
            ok, pwd = self._ask_pwd(s)
            if not ok:
                return
        else:
            pwd = ""
        self._install(pid, sftp_tab.SftpWidget(dict(s, user=s.get("user") or ""), pwd, kind=kind),
                      f'{kind.upper()} · ' + session_title(s), f'{kind.upper()}  {s.get("user") or "anonymous"}@{s["host"]}:{s["port"]}')

    def _open_sftp(self, pid, s):
        """Chuột phải phiên SSH -> Kết nối SFTP: tab SFTP thay cho Trang chủ."""
        ok, pwd = self._ask_pwd(s)
        if not ok:
            return
        self._install(pid, sftp_tab.SftpWidget(s, pwd), "SFTP · " + session_title(s),
                      f'SFTP  {s.get("user") or "?"}@{s["host"]}:{s["port"]}')

    def open_sftp_here(self, pid):
        """Tab SSH -> mở tab SFTP mới tại thư mục hiện tại của tab đó (dùng lại mật khẩu của phiên)."""
        page = self.pages.get(pid)
        if not isinstance(page, SshTerminal):
            return
        def go(cwd):
            if pid not in self.pages:
                return
            w = sftp_tab.SftpWidget(page.s, page.password, remote_cwd=cwd or "")
            npid = self._add_page(w, "SFTP · " + session_title(page.s))
            self._wire(w, npid)
            self.tabbar.setTabToolTip(self._index_of(npid), f'SFTP  {page.s.get("user") or "?"}@{page.s["host"]}:{page.s["port"]}')
            QTimer.singleShot(0, w.focus_in)
            if not cwd:
                QMessageBox.information(self, "RemoteTabs", tr("cwd_unknown"))
        page.query_cwd(go)

    def _close_index(self, i):
        pid = self.tabbar.tabData(i)
        self._close_pid(pid)

    def _close_pid(self, pid):
        i = self._index_of(pid)
        w = self.pages.pop(pid, None)
        if w is not None:
            try:
                w.shutdown()
            except Exception:
                pass
            self.stack.removeWidget(w)
            w.hide()
            self._graveyard.append(w)           # giữ sống một lúc để RDP tắt êm
            QTimer.singleShot(1500, lambda x=w: self._reap(x))
        if i >= 0:
            self.tabbar.removeTab(i)
        if self.tabbar.count() == 0:
            if len(WINDOWS) > 1:
                self.close()                    # cửa sổ phụ hết tab -> đóng
            else:
                self.new_tab()

    def _reap(self, w):
        if w in self._graveyard:
            self._graveyard.remove(w)
        w.setParent(None)
        w.deleteLater()

    # ---- tách / chuyển tab giữa các cửa sổ -------------------------------
    def _take_page(self, pid):
        """Gỡ trang khỏi cửa sổ này mà KHÔNG đóng (phiên vẫn sống). Trả về (widget, tiêu đề, tooltip)."""
        i = self._index_of(pid)
        w = self.pages.pop(pid)
        title, tip = self.tabbar.tabText(i), self.tabbar.tabToolTip(i)
        self.stack.removeWidget(w)
        self.tabbar.removeTab(i)
        return w, title, tip

    def _sync_winkeys(self):
        on = self.isFullScreen() and (CONFIG["rdp_fs_keys"] or "remote") != "local"
        for w in self.pages.values():
            if isinstance(w, RdpWidget):
                w.set_winkeys_remote(on)

    def adopt(self, widget, title, tip=""):
        pid = self._add_page(widget, title)
        i = self._index_of(pid)
        if tip:
            self.tabbar.setTabToolTip(i, tip)
        self._wire(widget, pid)
        widget.show()
        self._sync_winkeys()
        QTimer.singleShot(0, widget.focus_in)
        return pid

    def _detach_index(self, i, held=False):
        if 0 <= i < self.tabbar.count():
            self.detach_tab(self.tabbar.tabData(i), QCursor.pos(), held)

    def detach_tab(self, pid, at=None, held=False):
        """Tách một tab thành cửa sổ riêng (phiên SSH/RDP giữ nguyên, không kết nối lại)."""
        if self.tabbar.count() < 2 or pid not in self.pages:
            return None
        w, title, tip = self._take_page(pid)
        nw = MainWindow(self.store, home=False)
        nw.adopt(w, title, tip)
        size = QSize(1100, 700) if (self.isMaximized() or self.isFullScreen()) else self.size()
        nw.resize(size)
        if at is not None:
            nw.move(at.x() - 120, at.y() - MainWindow.BAR_H // 2)
        else:
            nw.move(self.x() + 40, self.y() + 40)
        nw.show()
        nw.raise_()
        nw.activateWindow()
        if held:
            QTimer.singleShot(60, lambda: nw.windowHandle() and nw.windowHandle().startSystemMove())
        return nw

    def open_winscp(self, pid):
        """Mở WinSCP tại thư mục hiện tại của tab SSH (dùng cùng host/port/user/mật khẩu của phiên)."""
        page = self.pages.get(pid)
        if not isinstance(page, SshTerminal):
            return
        exe = find_winscp(CONFIG["winscp"])
        if not exe:
            QMessageBox.warning(self, "RemoteTabs", tr("winscp_missing"))
            return
        def go(cwd):
            try:
                key = page.s.get("keyfile")
                args = [exe, winscp_url(page.s, None if key else page.password, cwd or "")]
                if key:
                    args.append("/privatekey=" + key)       # WinSCP tự hỏi passphrase (nếu có); key OpenSSH sẽ được nó đề nghị chuyển sang .ppk
                subprocess.Popen(args, close_fds=True,
                                 creationflags=0x00000008 if IS_WIN else 0)        # DETACHED_PROCESS
            except OSError as e:
                QMessageBox.warning(self, "RemoteTabs", tr("winscp_fail", e))
            else:
                if not cwd:
                    QMessageBox.information(self, "RemoteTabs", tr("cwd_unknown"))
        page.query_cwd(go)

    def move_tab(self, pid, target):
        """Chuyển tab sang một cửa sổ khác đang mở."""
        if target is self or pid not in self.pages:
            return
        w, title, tip = self._take_page(pid)
        target.adopt(w, title, tip)
        target.raise_()
        target.activateWindow()
        if self.tabbar.count() == 0:
            self.close()

    # ---- menu chuột phải -------------------------------------------------
    def _snap_menu(self, parent_menu):
        m = parent_menu.addMenu(tr("win_snap"))
        m.addAction(tr("snap_max"), lambda: self.snap_to("max"))
        m.addSeparator()
        for k in SNAP_ORDER:
            m.addAction(tr("snap_" + k), lambda k=k: self.snap_to(k))
        return m

    def show_window_menu(self, gpos):
        m = QMenu(self)
        self._snap_menu(m)
        m.addAction(tr("win_full_exit") if self.isFullScreen() else tr("win_full"), self.toggle_fullscreen)
        m.exec_(gpos)

    def show_tab_menu(self, i, gpos):
        pid = self.tabbar.tabData(i)
        m = QMenu(self)
        if isinstance(self.pages.get(pid), SshTerminal):
            m.addAction(tr("winscp_open"), lambda: self.open_winscp(pid))
            m.addAction(tr("sftp_here"), lambda: self.open_sftp_here(pid))
            m.addSeparator()
        a = m.addAction(tr("win_detach"), lambda: self.detach_tab(pid, None))
        a.setEnabled(self.tabbar.count() > 1)
        others = [w for w in WINDOWS if w is not self]
        if others:
            sub = m.addMenu(tr("win_moveto"))
            for n, w in enumerate(WINDOWS, 1):
                if w is not self:
                    cur = w.tabbar.tabText(w.tabbar.currentIndex()) if w.tabbar.count() else ""
                    sub.addAction(f"{tr('win_n', n)} - {cur}", lambda w=w: self.move_tab(pid, w))
        m.addSeparator()
        self._snap_menu(m)
        m.addAction(tr("win_full_exit") if self.isFullScreen() else tr("win_full"), self.toggle_fullscreen)
        m.addSeparator()
        m.addAction(tr("close_tab"), lambda: self._close_pid(pid))
        m.exec_(gpos)

    # ---- cửa sổ: phóng to / toàn màn hình / chia màn hình ----------------
    def toggle_max(self):
        if self.isFullScreen():
            self.toggle_fullscreen()
        elif self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def toggle_fullscreen(self):
        """Toàn màn hình - hàng tab vẫn nằm trên cùng."""
        if self.isFullScreen():
            self.showMaximized() if self._fs_was_max else self.showNormal()
            if self._native:
                QTimer.singleShot(80, self._reapply_frame)
        else:
            self._fs_was_max = self.isMaximized()
            self.showFullScreen()

    def snap_to(self, layout):
        """Chia màn hình: nửa trái/phải/trên/dưới, 1/4, 1/3, 2/3 của màn hình đang chứa cửa sổ."""
        if self.isFullScreen():
            self.showNormal()
        if layout == "max":
            self.showMaximized()
            return
        if layout == "restore":
            self.showNormal()
            return
        if self.isMaximized():
            self.showNormal()
        scr = self.screen() or QApplication.primaryScreen()
        self.setGeometry(snap_rect(scr.availableGeometry(), layout))

    def _reapply_frame(self):
        if self._native and IS_WIN:
            try:
                winframe.enable_native_frame(int(self.winId()))
            except Exception:
                pass

    def changeEvent(self, e):
        btn = getattr(self, "btn_max", None)
        if btn is not None:
            btn.setText("❐" if (self.isMaximized() or self.isFullScreen()) else "☐")
            self.btn_full.setToolTip(tr("win_full_exit") if self.isFullScreen() else tr("win_full"))
        if e.type() == QEvent.WindowStateChange:
            self._sync_winkeys()
            if self._dwm_done:
                self._apply_corners()
        super().changeEvent(e)

    # ---- bo góc kiểu Windows 11 -----------------------------------------
    def showEvent(self, e):
        super().showEvent(e)
        if IS_WIN and not self._dwm_done:
            self._dwm_done = True
            QTimer.singleShot(0, self._init_dwm)

    def _init_dwm(self):
        """Nhờ DWM (Windows 11) bo góc, đổ bóng và vẽ viền mảnh cho cửa sổ không viền.
        Trên Windows 10 các lệnh này bị bỏ qua êm → cửa sổ vuông góc như cũ."""
        if self._native:
            self._reapply_frame()
        try:
            hwnd = int(self.winId())

            class MARGINS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int),
                            ("t", ctypes.c_int), ("b", ctypes.c_int)]
            ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(
                hwnd, ctypes.byref(MARGINS(1, 1, 1, 1)))             # đổ bóng
            border = ctypes.c_uint(0x00423C3A)                       # COLORREF 0x00BBGGRR
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 34, ctypes.byref(border), 4)                   # DWMWA_BORDER_COLOR
        except Exception:
            pass
        self._apply_corners()

    def _apply_corners(self):
        if not IS_WIN:
            return
        try:
            square = self.isMaximized() or self.isFullScreen()
            pref = ctypes.c_int(1 if square else 2)    # DWMWCP_DONOTROUND / DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                int(self.winId()), 33, ctypes.byref(pref), 4)   # DWMWA_WINDOW_CORNER_PREFERENCE
        except Exception:
            pass

    def closeEvent(self, e):
        for w in list(self.pages.values()):
            try:
                w.shutdown()
            except Exception:
                pass
        if self in WINDOWS:
            WINDOWS.remove(self)
        super().closeEvent(e)

    # ---- khung gốc Windows ----------------------------------------------
    def _is_caption(self, lx, ly):
        """Điểm (toạ độ logic trong cửa sổ) có phải vùng kéo cửa sổ (trống trên hàng tab) không."""
        if ly >= self.BAR_H:
            return False
        p = QPoint(int(lx), int(ly))
        w = self.childAt(p)
        if w is None or isinstance(w, DragArea) or w.objectName() == "bar":
            return True
        if isinstance(w, TabBar):
            return w.tabAt(w.mapFrom(self, p)) < 0
        return False

    def _max_rect(self):
        if self.isFullScreen():
            return None
        p = self.btn_max.mapTo(self, QPoint(0, 0))
        return (p.x(), p.y(), p.x() + self.btn_max.width(), p.y() + self.btn_max.height())

    def _hot(self, on):
        if self.btn_max.property("hot") != on:
            self.btn_max.setProperty("hot", on)
            self.btn_max.style().unpolish(self.btn_max)
            self.btn_max.style().polish(self.btn_max)

    def _native_event(self, message):
        W = ctypes.wintypes
        msg = W.MSG.from_address(int(message))
        # KHÔNG gọi self.winId() ở đây: các thông điệp này đến ngay trong lúc cửa sổ đang được tạo,
        # winId() sẽ tạo lại cửa sổ -> đệ quy ("CreateWindowEx failed" / RecursionError).
        m, user32, hwnd = msg.message, ctypes.windll.user32, int(msg.hWnd or 0)
        if not hwnd or getattr(self, "btn_max", None) is None:
            return None                                  # chưa dựng xong giao diện
        if self._native:
            if m == winframe.WM_NCCALCSIZE:
                if msg.wParam:
                    winframe.nccalcsize(msg.lParam, bool(user32.IsZoomed(hwnd)) and not self.isFullScreen())
                return True, 0
            if m == winframe.WM_NCHITTEST:
                pt = W.POINT(ctypes.c_short(msg.lParam & 0xFFFF).value,
                             ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value)
                user32.ScreenToClient(hwnd, ctypes.byref(pt))
                dpr = self.devicePixelRatioF()
                lx, ly = pt.x / dpr, pt.y / dpr
                free = not user32.IsZoomed(hwnd) and not self.isFullScreen()
                hit = winframe.hit_test(lx, ly, self.width(), self.height(), self.EDGE,
                                        self._max_rect(), self._is_caption(lx, ly), free)
                if hit != winframe.HTMAXBUTTON:
                    self._hot(False)
                return True, hit
            if msg.wParam == winframe.HTMAXBUTTON:      # nút phóng to là vùng "non-client" -> tự xử lý
                if m == winframe.WM_NCMOUSEMOVE:
                    self._hot(True)
                    return True, 0
                if m == winframe.WM_NCLBUTTONDOWN:
                    return True, 0
                if m == winframe.WM_NCLBUTTONUP:
                    self._hot(False)
                    self.toggle_max()
                    return True, 0
            if m == winframe.WM_NCMOUSELEAVE:
                self._hot(False)
            if m == winframe.WM_NCRBUTTONUP and msg.wParam == winframe.HTCAPTION:
                self.show_window_menu(QCursor.pos())
                return True, 0
            return None
        if m == 0x0084 and not self.isMaximized():      # khung cổ điển: tự làm vùng đổi kích thước
            x = ctypes.c_short(msg.lParam & 0xFFFF).value
            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            rc = W.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rc))
            g = int(7 * self.devicePixelRatioF())
            L, R = x - rc.left < g, rc.right - x < g
            T, B = y - rc.top < g, rc.bottom - y < g
            hit = (13 if T and L else 14 if T and R else 16 if B and L else 17 if B and R else
                   10 if L else 11 if R else 12 if T else 15 if B else None)
            if hit:
                return True, hit
        return None

    def nativeEvent(self, eventType, message):
        if IS_WIN and eventType == b"windows_generic_MSG":
            try:
                r = self._native_event(message)
                if r is not None:
                    return r
            except Exception:
                pass
        return super().nativeEvent(eventType, message)


def refresh_all_homes():
    for w in WINDOWS:
        for page in w.pages.values():
            if isinstance(page, NewTabPage):
                page.refresh()



def parse_cli(argv):
    """Tham số dòng lệnh ghi đè Cài đặt (không lưu lại). Tham số lạ được chuyển cho Qt."""
    global DATA_FILE
    p = argparse.ArgumentParser(prog="RemoteTabs", add_help=False)
    p.add_argument("--data", help="đường dẫn file sessions.json")
    p.add_argument("--rdp-control", dest="rdp_control")
    p.add_argument("--rdp-dll", dest="rdp_dll")
    p.add_argument("--xserver")
    p.add_argument("--xserver-args", dest="xserver_args")
    p.add_argument("--x11-display", dest="x11_display")
    p.add_argument("--winscp")
    p.add_argument("--register-rdp", dest="register_rdp", action="store_true")
    p.add_argument("--unregister-rdp", dest="unregister_rdp", action="store_true")
    p.add_argument("--classic-frame", dest="classic_frame", action="store_true")
    p.add_argument("--version", action="store_true")
    ns, rest = p.parse_known_args(argv)
    if ns.version:
        msg = "RemoteTabs " + APP_VERSION
        if IS_WIN:      # bản --windowed không có console: hiện hộp thoại
            ctypes.windll.user32.MessageBoxW(0, msg, "RemoteTabs", 0x40)
        else:
            print(msg)
        sys.exit(0)
    global CLASSIC_FRAME
    CLASSIC_FRAME = bool(ns.classic_frame)
    CLI_ACTIONS.update(register=ns.register_rdp, unregister=ns.unregister_rdp)
    CLI_FILES[:] = [a for a in rest if a.lower().endswith(".rdp")]       # "Mở bằng" truyền đường dẫn file .rdp
    rest = [a for a in rest if a not in CLI_FILES]
    if ns.data:
        DATA_FILE = os.path.abspath(ns.data)
    for k in SETTING_KEYS:
        if getattr(ns, k, None):
            CLI_OVERRIDES[k] = getattr(ns, k)
    return rest


def ipc_name():
    """Tên kênh để lần chạy sau (vd. 'Mở bằng' file .rdp) chuyển file cho cửa sổ đang chạy: riêng từng user Windows + file dữ liệu."""
    who = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    return "RemoteTabs-%s-%s" % (who, hashlib.sha1(os.path.abspath(DATA_FILE).lower().encode()).hexdigest()[:10])


def send_to_running(name, files, timeout=800):
    """Gửi danh sách file tới bản đang chạy. True nếu có bản đang chạy nhận."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(timeout):
        return False
    if IS_WIN:
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)      # cho phép bản đang chạy đưa cửa sổ lên trên
        except Exception:
            pass
    sock.write(QByteArray((json.dumps({"open": files}) + "\n").encode("utf-8")))
    sock.flush()
    sock.waitForBytesWritten(timeout)               # trả False cả khi dữ liệu đã đi hết -> không dùng làm kết quả
    sock.disconnectFromServer()
    if sock.state() != QLocalSocket.UnconnectedState:
        sock.waitForDisconnected(timeout)
    return True


class FileServer(QLocalServer):
    """Nhận đường dẫn file từ lần chạy khác và gọi handler(list[str]) trong luồng giao diện."""

    def __init__(self, name, handler):
        super().__init__()
        self.handler = handler
        QLocalServer.removeServer(name)
        self.ok = self.listen(name)
        self.newConnection.connect(self._conn)

    def _conn(self):
        while self.hasPendingConnections():
            sock = self.nextPendingConnection()
            buf = bytearray()

            def read(sk=sock, b=buf):
                b += bytes(sk.readAll())
                while b"\n" in b:
                    line, _, rest = bytes(b).partition(b"\n")
                    b[:] = rest
                    try:
                        files = json.loads(line.decode("utf-8")).get("open", [])
                    except Exception:       # noqa: BLE001
                        continue
                    self.handler([f for f in files if isinstance(f, str)])
            sock.readyRead.connect(read)
            sock.disconnected.connect(read)
            sock.disconnected.connect(sock.deleteLater)


def open_files_in_app(files):
    """Mở các file .rdp trong cửa sổ đang hoạt động (hoặc cửa sổ đầu tiên) và đưa cửa sổ lên trên."""
    if not WINDOWS:
        return
    w = QApplication.activeWindow()
    if w not in WINDOWS:
        w = WINDOWS[0]
    if w.isMinimized():
        w.showNormal()
    for f in files:
        w.open_rdp_file(f)
    w.raise_()
    w.activateWindow()
    QApplication.alert(w)


def main():
    rest = parse_cli(sys.argv[1:])
    if IS_WIN:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RemoteTabs.App")
        except Exception:
            pass
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication([sys.argv[0]] + rest)
    load_user_fonts()
    app.setStyleSheet(STYLE)
    _ic = app_icon()
    if not _ic.isNull():
        app.setWindowIcon(_ic)
    app._tb_filter = _TitleBarFilter()
    app.installEventFilter(app._tb_filter)
    f = app.font()
    f.setFamily("Segoe UI")
    f.setPointSize(10)
    app.setFont(f)
    app.aboutToQuit.connect(XMGR.stop)          # tắt X server do ứng dụng bật (khi đóng cửa sổ cuối)
    if CLI_ACTIONS.get("register") or CLI_ACTIONS.get("unregister"):
        rdpfile.register_open_with(sys.executable, bool(CLI_ACTIONS.get("unregister")))
        sys.exit(0)
    files = [os.path.abspath(f) for f in CLI_FILES]
    name = ipc_name()
    if files and send_to_running(name, files):  # đã có RemoteTabs đang chạy -> mở file ở đó rồi thoát
        sys.exit(0)
    server = FileServer(name, open_files_in_app)
    w = MainWindow()
    w.show()
    if files:
        QTimer.singleShot(0, lambda: [w.open_rdp_file(f) for f in files])
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
