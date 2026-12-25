# -*- coding: utf-8 -*-
"""
Tab SFTP kiểu WinSCP: hai khung (máy local | máy SFTP), thao tác file cơ bản, kéo thả để sao chép
giữa hai khung (hỏi trước khi ghi đè), Open / Open with, sửa file từ xa rồi tự hỏi tải lên lại.

Module độc lập với app.py: app.py chỉ cần
    sftp_tab.set_lang_getter(lambda: LANG)
    w = sftp_tab.SftpWidget(session, password, remote_cwd="")
và coi w như một trang tab (có close_requested, focus_in(), shutdown()).
"""
import os
import sys
import stat as pystat
import time
import json
import shutil
import string
import tempfile
import threading
import posixpath
import subprocess
import re
import io
import ftplib
import calendar
import ntpath
import fnmatch

import paramiko
import sshcompat
from PyQt5.QtCore import (Qt, QObject, QRunnable, QThreadPool, QThread, pyqtSignal, QTimer, QMimeData, QUrl, QEvent, QPoint)
from PyQt5.QtGui import QDrag, QDesktopServices
from PyQt5.QtWidgets import (QDialog, QComboBox, QFrame, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTreeWidget, QTreeWidgetItem,
                             QLineEdit, QToolButton, QLabel, QPushButton, QProgressBar, QMenu, QMessageBox,
                             QInputDialog, QFileDialog, QAbstractItemView, QStyle, QApplication, QCheckBox,
                             QShortcut)
from PyQt5.QtGui import QKeySequence

IS_WIN = sys.platform == "win32"
MIME = "application/x-remotetabs-sftp"

_lang = lambda: "vi"      # noqa: E731


_editor = lambda: ""          # noqa: E731  (app.py gán: đường dẫn trình soạn thảo trong Cài đặt)


_open_default = lambda: "editor"   # noqa: E731  ("editor" | "system")


def set_open_getter(fn):
    global _open_default
    _open_default = fn


def set_editor_getter(fn):
    global _editor
    _editor = fn


def set_lang_getter(fn):
    global _lang
    _lang = fn


_S = {
    "local": ("Máy này (local)", "This computer (local)"),
    "up": ("Lên một cấp", "Parent folder"),
    "home": ("Thư mục home", "Home folder"),
    "refresh": ("Làm mới (Ctrl+R)", "Refresh (Ctrl+R)"),
    "hidden": ("Hiện file ẩn", "Show hidden files"),
    "upload": ("Tải lên  ➜", "Upload  ➜"),
    "download": ("➜  Tải xuống", "➜  Download"),
    "upload_tip": ("Sao chép mục đang chọn ở khung trái sang máy SFTP", "Copy the selection on the left to the SFTP host"),
    "download_tip": ("Sao chép mục đang chọn ở khung phải về máy này", "Copy the selection on the right to this computer"),
    "reconnect": ("Kết nối lại", "Reconnect"),
    "connecting": ("Đang kết nối {0} …", "Connecting to {0} …"),
    "connected": ("Đã kết nối {0}", "Connected to {0}"),
    "conn_fail": ("Kết nối thất bại: {0}", "Connection failed: {0}"),
    "conn_lost": ("Mất kết nối tới máy chủ. Bấm “Kết nối lại”.", "Connection to the server was lost. Click “Reconnect”."),
    "col_name": ("Tên", "Name"), "col_size": ("Kích thước", "Size"),
    "col_mod": ("Ngày sửa", "Modified"), "col_rights": ("Quyền", "Rights"),
    "m_open": ("Mở", "Open"),
    "m_openwith": ("Mở bằng…", "Open with…"),
    "m_edit": ("Sửa (tự tải lên khi lưu)", "Edit (auto-upload on save)"),
    "m_up": ("Tải lên máy chủ", "Upload"), "m_down": ("Tải về máy này", "Download"),
    "m_newdir": ("Thư mục mới…  (F7)", "New folder…  (F7)"),
    "m_newfile": ("File mới…  (Shift+F4)", "New file…  (Shift+F4)"),
    "m_rename": ("Đổi tên…  (F2)", "Rename…  (F2)"),
    "m_delete": ("Xoá…  (Del)", "Delete…  (Del)"),
    "m_chmod": ("Quyền (chmod)…", "Permissions (chmod)…"),
    "m_copypath": ("Sao chép đường dẫn", "Copy path"),
    "m_refresh": ("Làm mới", "Refresh"),
    "m_selall": ("Chọn tất cả", "Select all"),
    "new_dir_t": ("Thư mục mới", "New folder"), "new_dir_p": ("Tên thư mục:", "Folder name:"),
    "new_file_t": ("File mới", "New file"), "new_file_p": ("Tên file:", "File name:"),
    "rename_t": ("Đổi tên", "Rename"), "rename_p": ("Tên mới:", "New name:"),
    "chmod_t": ("Quyền truy cập", "Permissions"), "chmod_p": ("Quyền (dạng bát phân, vd 644, 755):", "Mode (octal, e.g. 644, 755):"),
    "bad_name": ("Tên không hợp lệ.", "Invalid name."),
    "del_q": ("Xoá {0} mục đã chọn?\n\n{1}\n\nThư mục sẽ bị xoá cùng toàn bộ nội dung.", "Delete {0} selected item(s)?\n\n{1}\n\nFolders are deleted with all their contents."),
    "err": ("Lỗi: {0}", "Error: {0}"),
    "exists": ("“{0}” đã tồn tại.", "“{0}” already exists."),
    "items": ("{0} mục", "{0} items"),
    "sel": ("{0} mục · đã chọn {1}", "{0} items · {1} selected"),
    "xfer_scan": ("Đang chuẩn bị…", "Preparing…"),
    "xfer": ("{0}  ({1}/{2})", "{0}  ({1}/{2})"),
    "cancel": ("Huỷ", "Cancel"),
    "xfer_done": ("Xong: {0} file, bỏ qua {1}", "Done: {0} file(s), {1} skipped"),
    "xfer_cancel": ("Đã huỷ.", "Cancelled."),
    "xfer_errors": ("Có {0} lỗi khi truyền:\n\n{1}", "{0} error(s) during the transfer:\n\n{1}"),
    "cf_title": ("File đã tồn tại", "File already exists"),
    "cf_text": ("<b>{0}</b> đã có ở đích.<br><br>Nguồn: {1}, {2}<br>Đích: {3}, {4}<br><br>Ghi đè?",
                "<b>{0}</b> already exists at the destination.<br><br>Source: {1}, {2}<br>Destination: {3}, {4}<br><br>Replace it?"),
    "cf_replace": ("Ghi đè", "Replace"), "cf_replace_all": ("Ghi đè tất cả", "Replace all"),
    "cf_skip": ("Bỏ qua", "Skip"), "cf_skip_all": ("Bỏ qua tất cả", "Skip all"),
    "cf_newer": ("Ghi đè nếu nguồn mới hơn (tất cả)", "Replace all if newer"),
    "ftp_unparsed": ("Máy chủ FTP trả về danh sách mà app không đọc được định dạng. Dòng mẫu:\n\n{0}\n\nHãy gửi dòng này cho người phát triển để bổ sung.", "The FTP server returned a listing in a format that could not be parsed. Sample line:\n\n{0}\n\nPlease report this line so support can be added."),
    "search": ("Tìm file (Ctrl+F)", "Find files (Ctrl+F)"),
    "s_title": ("Tìm file · {0}", "Find files · {0}"),
    "s_ph": ("Ví dụ: tmp*.txt   hoặc   *.log;*.conf   hoặc   báo cáo", "e.g. tmp*.txt   or   *.log;*.conf   or   report"),
    "s_hint": ("* = nhiều ký tự bất kỳ, ? = một ký tự. Không có * ? thì tìm tên có chứa chuỗi đó. Nhiều mẫu: ngăn bằng ; hoặc ,",
               "* = any characters, ? = one character. Without * or ? it finds names containing the text. Several patterns: separate with ; or ,"),
    "s_from": ("Tìm trong: {0}", "Search in: {0}"),
    "s_sub": ("Cả thư mục con", "Include subfolders"),
    "s_case": ("Phân biệt hoa/thường", "Match case"),
    "s_all": ("File và thư mục", "Files and folders"), "s_files": ("Chỉ file", "Files only"), "s_dirs": ("Chỉ thư mục", "Folders only"),
    "s_start": ("Tìm", "Search"), "s_stop": ("Dừng", "Stop"),
    "s_scanning": ("Đang quét… {0} thư mục, {1} kết quả", "Scanning… {0} folders, {1} results"),
    "s_done": ("Xong: {0} kết quả, đã quét {1} thư mục{2}", "Done: {0} results, {1} folders scanned{2}"),
    "s_trunc": (" (dừng ở giới hạn {0} kết quả)", " (stopped at the {0}-result limit)"),
    "s_stopped": ("Đã dừng: {0} kết quả, đã quét {1} thư mục", "Stopped: {0} results, {1} folders scanned"),
    "s_goto": ("Đi tới vị trí", "Go to location"),
    "col_folder": ("Thư mục", "Folder"),
    "pc": ("Máy tính", "This PC"),
    "path_edit": ("Gõ đường dẫn (Ctrl+L). Tab = gợi ý thư mục", "Type a path (Ctrl+L). Tab = complete folder names"),
    "path_more": ("Các thư mục cấp trên", "Parent folders"),
    "path_none": ("Không có thư mục nào khớp", "No matching folder"),
    "path_more_n": ("… còn {0} mục", "… {0} more"),
    "type_clash": ("“{0}”: đích là thư mục nhưng nguồn là file (hoặc ngược lại)", "“{0}”: destination type differs from the source"),
    "link_skip": ("“{0}”: bỏ qua liên kết tới thư mục", "“{0}”: directory link skipped"),
    "edit_changed": ("File “{0}” đã được sửa.\nTải lên lại máy chủ?", "“{0}” was modified.\nUpload it back to the server?"),
    "edit_watch": ("Đang theo dõi “{0}”: lưu file trong trình soạn thảo, app sẽ hỏi tải lên máy chủ.", "Watching “{0}”: save it in the editor and the app will offer to upload it."),
    "open_dl": ("Đang tải “{0}” để mở…", "Downloading “{0}” to open it…"),
    "pick_prog": ("Chọn chương trình để mở", "Choose a program"),
    "launch_fail": ("Không mở được: {0}", "Could not open: {0}"),
}


def T(key, *a):
    s = _S[key][0 if _lang() == "vi" else 1]
    return s.format(*a) if a else s


def human(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{int(n)} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def fmt_time(t):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""
    except (OverflowError, OSError, ValueError):
        return ""


# --------------------------------------------------------------------------
# Hệ thống file: cùng một giao diện cho local và SFTP
# --------------------------------------------------------------------------
class Entry:
    __slots__ = ("name", "is_dir", "size", "mtime", "mode", "is_link")

    def __init__(self, name, is_dir, size=0, mtime=0, mode=None, is_link=False):
        self.name, self.is_dir, self.size, self.mtime, self.mode, self.is_link = name, is_dir, size, mtime, mode, is_link


class LocalFS:
    remote = False

    def home(self):
        return os.path.expanduser("~")

    def norm(self, p):
        return os.path.abspath(p) if p else ""

    def join(self, a, b):
        return os.path.join(a, b) if a else b

    def basename(self, p):
        return os.path.basename(p.rstrip("\\/")) or p

    def parent(self, p):
        if not p:
            return ""
        if IS_WIN:
            if os.path.splitdrive(p)[1] in ("", "\\", "/"):
                return ""                                   # gốc ổ đĩa -> danh sách ổ đĩa
            q = os.path.dirname(p.rstrip("\\/"))
            return q + "\\" if len(q) == 2 and q[1] == ":" else q
        return os.path.dirname(p.rstrip("/")) or "/"

    def listdir(self, p):
        if IS_WIN and p == "":
            return [Entry(f"{c}:\\", True) for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
        out = []
        with os.scandir(p) as it:
            for de in it:
                try:
                    st = de.stat()
                    is_dir = pystat.S_ISDIR(st.st_mode)
                    out.append(Entry(de.name, is_dir, 0 if is_dir else st.st_size, st.st_mtime, st.st_mode, de.is_symlink()))
                except OSError:
                    out.append(Entry(de.name, False))
        return out

    def stat(self, p):
        try:
            st = os.stat(p)
        except OSError:
            return None
        d = pystat.S_ISDIR(st.st_mode)
        return Entry(os.path.basename(p), d, 0 if d else st.st_size, st.st_mtime, st.st_mode)

    def mkdir(self, p):
        os.mkdir(p)

    def touch(self, p):
        with open(p, "x"):
            pass

    def rename(self, a, b):
        if os.path.lexists(b):
            raise OSError(T("exists", os.path.basename(b)))
        os.rename(a, b)

    def remove_tree(self, p):
        if os.path.islink(p) or not os.path.isdir(p):
            os.remove(p)
        else:
            shutil.rmtree(p, onerror=lambda f, pth, e: (os.chmod(pth, 0o700), f(pth)))

    def chmod(self, p, mode):
        os.chmod(p, mode)


class RemoteFS:
    remote = True

    def __init__(self, sftp):
        self.sftp = sftp
        self.lock = threading.RLock()

    def home(self):
        with self.lock:
            return self.sftp.normalize(".")

    def norm(self, p):
        """Chuẩn hoá đường dẫn bằng realpath của máy chủ; máy chủ không cho (hoặc lỗi) thì dùng đường dẫn đã cho."""
        with self.lock:
            try:
                return self.sftp.normalize(p or ".")
            except (IOError, OSError, EOFError, paramiko.SSHException):
                if not self.alive() or not p or not p.startswith("/"):
                    raise
                return posixpath.normpath(p)

    def join(self, a, b):
        return posixpath.join(a, b)

    def basename(self, p):
        return posixpath.basename(p.rstrip("/")) or p

    def parent(self, p):
        return posixpath.dirname(p.rstrip("/")) or "/"

    @staticmethod
    def _entry(a, resolved=None):
        mode = a.st_mode or 0
        link = pystat.S_ISLNK(mode)
        if link and resolved is not None:
            mode = resolved.st_mode or mode
            size, mtime = resolved.st_size, resolved.st_mtime
        else:
            size, mtime = a.st_size or 0, a.st_mtime or 0
        d = pystat.S_ISDIR(mode)
        return Entry(getattr(a, "filename", None) or "", d, 0 if d else size, mtime, mode, link)

    def listdir(self, p):
        with self.lock:
            attrs = self.sftp.listdir_attr(p)
            out = []
            for a in attrs:
                res = None
                if pystat.S_ISLNK(a.st_mode or 0):
                    try:
                        res = self.sftp.stat(posixpath.join(p, a.filename))
                    except (IOError, OSError, EOFError, paramiko.SSHException):
                        if not self.alive():
                            raise
                        res = None
                out.append(self._entry(a, res))
            return out

    def stat(self, p):
        with self.lock:
            try:
                a = self.sftp.stat(p)
            except (IOError, OSError):
                return None
        e = self._entry(a)
        e.name = posixpath.basename(p)
        return e

    def mkdir(self, p):
        with self.lock:
            self.sftp.mkdir(p)

    def touch(self, p):
        with self.lock:
            if self.stat(p) is not None:
                raise IOError(T("exists", posixpath.basename(p)))
            f = self.sftp.open(p, "w")
            f.close()

    def rename(self, a, b):
        with self.lock:
            if self.stat(b) is not None:
                raise IOError(T("exists", posixpath.basename(b)))
            self.sftp.rename(a, b)

    def replace(self, tmp, dst):
        """Đổi tên tmp thành dst, ghi đè nếu dst đã có."""
        with self.lock:
            try:
                self.sftp.posix_rename(tmp, dst)
            except (IOError, OSError):
                try:
                    self.sftp.remove(dst)
                except (IOError, OSError):
                    pass
                self.sftp.rename(tmp, dst)

    def remove_tree(self, p):
        with self.lock:
            a = self.sftp.lstat(p)
            if not pystat.S_ISDIR(a.st_mode or 0):
                self.sftp.remove(p)
                return
            for c in self.sftp.listdir_attr(p):
                self.remove_tree(posixpath.join(p, c.filename))
            self.sftp.rmdir(p)

    def chmod(self, p, mode):
        with self.lock:
            self.sftp.chmod(p, mode)

    def remove_quiet(self, p):
        with self.lock:
            try:
                self.sftp.remove(p)
            except (IOError, OSError):
                pass

    # -- truyền file (gọi từ luồng truyền, kết nối riêng) --
    def put(self, local, remote, cb):
        self.sftp.put(local, remote, callback=cb, confirm=False)

    def get(self, remote, local, cb):
        self.sftp.get(remote, local, callback=cb)

    def utime(self, p, mtime):
        try:
            self.sftp.utime(p, (mtime, mtime))
        except (IOError, OSError):
            pass

    def alive(self):
        t = self.sftp.get_channel().get_transport() if self.sftp.get_channel() else None
        return bool(t and t.is_active())

    def close(self):
        try:
            self.sftp.close()
        except Exception:               # noqa: BLE001
            pass


_UNIX_PERM = re.compile(r"^([\-dlbcpsDT])([rwxsStTl\-]{9})[+@.]?\s")
_UNIX_DATE = re.compile(r"\s(\d+)\s+(\S{3,9}\.?)\s+(\d{1,2})\s+(\d{4}|\d{1,2}:\d{2})\s+(.+)$")
_DOS_LINE = re.compile(r"^(\d{2})-(\d{2})-(\d{2,4})\s+(\d{1,2}):(\d{2})\s*([AaPp][Mm])?\s+(<DIR>|\d+)\s+(.+)$")
_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}


def _mlsd_time(v):
    try:
        return calendar.timegm(time.strptime(v.split(".")[0], "%Y%m%d%H%M%S"))
    except (ValueError, OverflowError):
        return 0



# --- bảng mã UTF-8 "khoan dung" cho FTP: byte không hợp lệ được giữ lại (surrogateescape) thay vì ném lỗi giữa chừng.
# (Lỗi giải mã khi đang nhận danh sách làm bỏ dở phản hồi 226 -> các lệnh sau bị lệch phản hồi, ví dụ "200 Type set to A".)
import codecs


class _TolDec(codecs.BufferedIncrementalDecoder):
    def _buffer_decode(self, data, errors, final):
        return codecs.utf_8_decode(data, "surrogateescape", final)


class _TolEnc(codecs.IncrementalEncoder):
    def encode(self, s, final=False):
        return codecs.utf_8_encode(s, "surrogateescape")[0]


def _tol_search(name):
    if name not in ("rt-utf8", "rt_utf8"):
        return None
    return codecs.CodecInfo(
        name="rt-utf8",
        encode=lambda s, errors="strict": codecs.utf_8_encode(s, "surrogateescape"),
        decode=lambda b, errors="strict": codecs.utf_8_decode(b, "surrogateescape", True),
        incrementalencoder=_TolEnc, incrementaldecoder=_TolDec)


codecs.register(_tol_search)

class FtpFS:
    """FTP/FTPS (cổng 21) với cùng giao diện như RemoteFS. ftplib chỉ có một kênh lệnh nên mọi lệnh được khoá lại;
    luồng truyền dùng một kết nối FTP riêng."""
    remote = True

    def __init__(self, host, port, user, password, secure=False, timeout=20):
        self.args = (host, int(port), user or "anonymous", password if user else (password or "anonymous@"), secure, timeout)
        self.lock = threading.RLock()
        self.dead = False
        self.unparsed = []
        self.ftp = None
        self._connect()

    def _connect(self):
        host, port, user, pwd, secure, timeout = self.args
        f = ftplib.FTP_TLS(timeout=timeout) if secure else ftplib.FTP(timeout=timeout)
        f.encoding = "rt-utf8"
        f.connect(host, port)
        f.login(user, pwd)
        if secure:
            f.prot_p()
        f.voidcmd("TYPE I")
        self.ftp = f
        self.dead = False
        try:
            self._feats = f.sendcmd("FEAT").upper()
        except ftplib.all_errors:
            self._feats = ""

    # -- phát hiện mất kết nối --
    def _guard(self, fn):
        with self.lock:
            try:
                return fn()
            except EOFError:
                self.dead = True
                raise
            except ftplib.error_temp as e:
                if str(e).startswith("421"):
                    self.dead = True
                raise
            except (ConnectionError, TimeoutError, BrokenPipeError, ValueError, OSError):
                # lỗi ở kênh dữ liệu (thư mục không đọc được, cổng PASV bị chặn, timeout...) chưa chắc là mất kết nối:
                # kiểm tra lại kênh điều khiển bằng NOOP, còn sống thì chỉ báo lỗi của thao tác đó
                if not self._control_ok():
                    self.dead = True
                raise

    def _control_ok(self):
        try:
            self.ftp.voidcmd("NOOP")
            return True
        except Exception:               # noqa: BLE001
            return False

    def alive(self):
        return not self.dead

    def ping(self):
        self._guard(lambda: self.ftp.voidcmd("NOOP"))

    def close(self):
        try:
            self.ftp.quit()
        except Exception:               # noqa: BLE001
            try:
                self.ftp.close()
            except Exception:           # noqa: BLE001
                pass

    # -- đường dẫn (kiểu POSIX) --
    def home(self):
        return self._guard(lambda: self.ftp.pwd()) or "/"

    def norm(self, p):
        if not p or p == ".":
            return self.home()
        if not p.startswith("/"):
            p = posixpath.join(self.home(), p)
        return posixpath.normpath(p)

    def join(self, a, b):
        return posixpath.join(a, b)

    def basename(self, p):
        return posixpath.basename(p.rstrip("/")) or p

    def parent(self, p):
        return posixpath.dirname(p.rstrip("/")) or "/"

    # -- liệt kê --
    def _parse_list(self, lines):
        """Đọc kết quả LIST: kiểu Unix (ls -l, nhiều biến thể) và kiểu DOS/IIS. Dòng không đọc được ghi vào self.unparsed."""
        out, bad = [], []
        for raw in lines:
            ln = raw.rstrip("\r\n")
            if not ln.strip() or ln.lower().startswith("total"):
                continue
            e = self._parse_unix(ln) or self._parse_dos(ln)
            if e is None:
                bad.append(ln)
            elif e.name not in (".", ".."):
                out.append(e)
        self.unparsed = bad
        return out

    @staticmethod
    def _parse_unix(ln):
        m = _UNIX_PERM.match(ln)
        if not m:
            return None
        d = _UNIX_DATE.search(ln)
        if not d:
            return None
        size_txt, mon, day, yt, name = d.groups()           # số ngay trước tên tháng chính là kích thước
        name = name.strip()
        link = m.group(1) == "l"
        if link and " -> " in name:
            name = name.split(" -> ")[0]
        mi = _MONTHS.get(mon.lower().rstrip(".")[:3])
        t = 0
        try:
            if mi:
                if ":" in yt:
                    yr = time.localtime().tm_year
                    t = time.mktime(time.strptime(f"{yr} {mi} {day} {yt}", "%Y %m %d %H:%M"))
                    if t > time.time() + 86400:
                        t = time.mktime(time.strptime(f"{yr - 1} {mi} {day} {yt}", "%Y %m %d %H:%M"))
                else:
                    t = time.mktime(time.strptime(f"{yt} {mi} {day}", "%Y %m %d"))
        except (ValueError, OverflowError):
            t = 0
        mode = 0
        for i, ch in enumerate(m.group(2)):
            if ch != "-":
                mode |= 1 << (8 - i)
        isdir = m.group(1) in ("d", "D")
        mode |= pystat.S_IFDIR if isdir else (pystat.S_IFLNK if link else pystat.S_IFREG)
        return Entry(name, isdir, 0 if isdir else int(size_txt), t, mode, link)

    @staticmethod
    def _parse_dos(ln):
        m = _DOS_LINE.match(ln.strip())
        if not m:
            return None
        mo, dy, yr, hh, mm, ap, sz, name = m.groups()
        try:
            y = int(yr)
            y = y + (2000 if y < 70 else 1900) if y < 100 else y
            h = int(hh) % 12 + (12 if (ap or "").lower() == "pm" else 0) if ap else int(hh)
            t = time.mktime((y, int(mo), int(dy), h, int(mm), 0, 0, 0, -1))
        except (ValueError, OverflowError):
            t = 0
        isdir = sz.upper() == "<DIR>"
        return Entry(name.strip(), isdir, 0 if isdir else int(sz), t, None, False)

    def listdir(self, p):
        def work():
            ents = None
            if "MLST" in self._feats or "MLSD" in self._feats:
                try:
                    ents = []
                    for name, facts in self.ftp.mlsd(p, facts=["type", "size", "modify", "unix.mode", "perm"]):
                        t = facts.get("type", "").lower()
                        if t in ("cdir", "pdir") or name in (".", ".."):
                            continue
                        d = t == "dir"
                        mode = None
                        if facts.get("unix.mode"):
                            try:
                                mode = int(facts["unix.mode"], 8) | (pystat.S_IFDIR if d else pystat.S_IFREG)
                            except ValueError:
                                mode = None
                        ents.append(Entry(name, d, 0 if d else int(facts.get("size", 0) or 0),
                                          _mlsd_time(facts.get("modify", "")), mode, t.startswith("os.unix=slink")))
                except ftplib.error_perm:
                    ents = None
                if ents:
                    self.unparsed = []
                    return ents
            # MLSD không có / lỗi / trả rỗng -> LIST (vào thư mục rồi LIST, tương thích nhiều máy chủ hơn LIST <đường dẫn>)
            parsed = []
            try:
                self.ftp.cwd(p or "/")
            except ftplib.error_perm:
                raise
            for cmd in ("LIST -a", "LIST"):
                lines = []
                try:
                    self.ftp.retrlines(cmd, lines.append)
                except ftplib.error_perm:
                    continue
                parsed = self._parse_list(lines)
                if parsed or self.unparsed:
                    break
            return parsed if (parsed or ents is None) else ents
        self.unparsed = []
        return self._guard(work)

    def stat(self, p):
        if p in ("/", ""):
            return Entry("/", True)
        par, name = posixpath.split(p.rstrip("/"))
        try:
            for e in self.listdir(par or "/"):
                if e.name == name:
                    return e
        except ftplib.error_perm:
            return None
        return None

    # -- thao tác --
    def mkdir(self, p):
        self._guard(lambda: self.ftp.mkd(p))

    def touch(self, p):
        if self.stat(p) is not None:
            raise IOError(T("exists", posixpath.basename(p)))
        self._guard(lambda: self.ftp.storbinary("STOR " + p, io.BytesIO(b"")))

    def rename(self, a, b):
        if self.stat(b) is not None:
            raise IOError(T("exists", posixpath.basename(b)))
        self._guard(lambda: self.ftp.rename(a, b))

    def replace(self, tmp, dst):
        def work():
            try:
                self.ftp.rename(tmp, dst)
            except ftplib.error_perm:
                try:
                    self.ftp.delete(dst)
                except ftplib.error_perm:
                    pass
                self.ftp.rename(tmp, dst)
        self._guard(work)

    def remove_tree(self, p):
        e = self.stat(p)
        if e is not None and e.is_dir and not e.is_link:
            for c in self.listdir(p):
                self.remove_tree(posixpath.join(p, c.name))
            self._guard(lambda: self.ftp.rmd(p))
        else:
            self._guard(lambda: self.ftp.delete(p))

    def remove_quiet(self, p):
        try:
            self._guard(lambda: self.ftp.delete(p))
        except Exception:               # noqa: BLE001
            pass

    def chmod(self, p, mode):
        self._guard(lambda: self.ftp.voidcmd(f"SITE CHMOD {mode:o} {p}"))

    # -- truyền file --
    def _abort_reset(self):
        """Sau khi huỷ/lỗi giữa chừng kênh lệnh có thể lệch trạng thái -> nối lại cho chắc."""
        try:
            self.ftp.close()
        except Exception:               # noqa: BLE001
            pass
        self._connect()

    def put(self, local, remote, cb):
        sent = [0]

        def on_block(b):
            sent[0] += len(b)
            cb(sent[0])
        with self.lock:
            try:
                with open(local, "rb") as f:
                    self.ftp.storbinary("STOR " + remote, f, blocksize=65536, callback=on_block)
            except BaseException:
                try:
                    self._abort_reset()
                except Exception:       # noqa: BLE001
                    self.dead = True
                raise

    def get(self, remote, local, cb):
        got = [0]
        with self.lock:
            try:
                with open(local, "wb") as f:
                    def w(b):
                        f.write(b)
                        got[0] += len(b)
                        cb(got[0])
                    self.ftp.retrbinary("RETR " + remote, w, blocksize=65536)
            except BaseException:
                try:
                    self._abort_reset()
                except Exception:       # noqa: BLE001
                    self.dead = True
                raise

    def utime(self, p, mtime):
        if "MFMT" in self._feats:
            try:
                self._guard(lambda: self.ftp.voidcmd("MFMT %s %s" % (time.strftime("%Y%m%d%H%M%S", time.gmtime(mtime)), p)))
            except Exception:           # noqa: BLE001
                pass


# --------------------------------------------------------------------------
# Chạy tác vụ nền
# --------------------------------------------------------------------------
class _Sig(QObject):
    done = pyqtSignal(object, object)


class _Task(QRunnable):
    def __init__(self, fn, sig):
        super().__init__()
        self.fn, self.sig = fn, sig

    def run(self):
        try:
            r, e = self.fn(), None
        except Exception as ex:             # noqa: BLE001
            r, e = None, ex
        self.sig.done.emit(r, e)


_KEEP = set()


def run_async(fn, cb):
    """Chạy fn() ở luồng nền, rồi gọi cb(kết quả, lỗi) ở luồng giao diện."""
    sig = _Sig()
    _KEEP.add(sig)

    def fin(r, e):
        _KEEP.discard(sig)
        cb(r, e)
    sig.done.connect(fin)
    QThreadPool.globalInstance().start(_Task(fn, sig))


# --------------------------------------------------------------------------
# Truyền file (luồng riêng): có tiến độ, huỷ, hỏi khi gặp file trùng
# --------------------------------------------------------------------------
class _Cancelled(Exception):
    pass


class Transfer(QThread):
    progress = pyqtSignal(str, int, int, object, object)     # tên file, thứ tự, tổng số file, byte xong, tổng byte
    conflict = pyqtSignal(dict)
    finished_job = pyqtSignal(object)

    def __init__(self, kind, src_fs, dst_fs, paths, dest_dir, force=False, on_done=None):
        super().__init__()
        self.kind, self.src, self.dst = kind, src_fs, dst_fs
        self.paths, self.dest_dir, self.force, self.on_done = list(paths), dest_dir, force, on_done
        self.errors, self.done_files, self.skipped = [], 0, 0
        self.cancelled = False
        self._stop = False
        self._evt = threading.Event()
        self._answer = "cancel"
        self._policy = None
        self._bytes = 0
        self.total = 0
        self.plan = []
        self._last = 0.0

    # -- điều khiển từ giao diện --
    def cancel(self):
        self._stop = True
        self._answer = "cancel"
        self._evt.set()

    def answer(self, a):
        self._answer = a
        self._evt.set()

    # -- chạy --
    def run(self):
        try:
            self.progress.emit("", 0, 0, 0, 0)
            for p in self.paths:
                self._scan(p, self.dst.join(self.dest_dir, self.src.basename(p)), 0)
            self._execute()
        except _Cancelled:
            self.cancelled = True
        except Exception as e:          # noqa: BLE001
            self.errors.append(("", str(e)))
        self.finished_job.emit(self)

    def _check(self):
        if self._stop:
            raise _Cancelled()

    def _scan(self, sp, dp, depth):
        self._check()
        e = self.src.stat(sp)
        if e is None:
            self.errors.append((sp, "not found"))
            return
        if e.is_dir:
            if depth > 40:
                return
            self.plan.append(("dir", sp, dp, 0, 0))
            for c in self.src.listdir(sp):
                if c.is_link and c.is_dir:
                    self.errors.append((self.src.join(sp, c.name), T("link_skip", c.name)))
                    continue
                self._scan(self.src.join(sp, c.name), self.dst.join(dp, c.name), depth + 1)
        else:
            self.plan.append(("file", sp, dp, e.size, e.mtime))
            self.total += e.size

    def _ask(self, name, sp_e, dp_e):
        self._evt.clear()
        self.conflict.emit({"name": name, "src": sp_e, "dst": dp_e})
        self._evt.wait()
        if self._answer == "cancel":
            raise _Cancelled()
        return self._answer

    def _execute(self):
        nfiles = sum(1 for x in self.plan if x[0] == "file")
        idx = 0
        for kind, sp, dp, size, mtime in self.plan:
            self._check()
            if kind == "dir":
                st = self.dst.stat(dp)
                if st is None:
                    try:
                        self.dst.mkdir(dp)
                    except Exception as e:      # noqa: BLE001
                        self.errors.append((dp, str(e)))
                elif not st.is_dir:
                    self.errors.append((dp, T("type_clash", dp)))
                continue
            idx += 1
            name = self.src.basename(sp)
            self.progress.emit(name, idx, nfiles, self._bytes, self.total)
            st = self.dst.stat(dp)
            if st is not None:
                if st.is_dir:
                    self.errors.append((dp, T("type_clash", name)))
                    self._bytes += size
                    continue
                if not self.force:
                    pol = self._policy
                    if pol is None:
                        a = self._ask(name, self.src.stat(sp), st)
                        if a in ("replace_all", "skip_all", "newer_all"):
                            self._policy = pol = a
                        else:
                            pol = a
                    if pol == "skip_all" or pol == "skip" or (pol == "newer_all" and not (mtime and mtime > (st.mtime or 0))):
                        self.skipped += 1
                        self._bytes += size
                        continue
            try:
                self._copy(sp, dp, size, mtime, name, idx, nfiles)
                self.done_files += 1
            except _Cancelled:
                raise
            except Exception as e:          # noqa: BLE001
                self.errors.append((sp, str(e)))
                self._bytes += size

    def _cb_factory(self, name, idx, nfiles, size):
        base = self._bytes

        def cb(sent, _total=None):
            if self._stop:
                raise _Cancelled()
            now = time.time()
            if now - self._last > 0.08 or sent >= size:
                self._last = now
                self.progress.emit(name, idx, nfiles, base + sent, self.total)
        return cb

    def _copy(self, sp, dp, size, mtime, name, idx, nfiles):
        tmp = dp + ".rtpart"
        cb = self._cb_factory(name, idx, nfiles, size)
        try:
            if self.kind == "up":
                try:
                    old = self.dst.stat(dp)
                    exists = old is not None and not old.is_dir
                except Exception:                       # noqa: BLE001
                    exists = False
                if exists:
                    # file đã có: ghi đè TẠI CHỖ (mở file cũ rồi ghi) -> giữ nguyên chủ sở hữu, quyền, ACL, hard link...
                    # chỉ sửa được khi tài khoản có quyền ghi vào file đó
                    self.dst.put(sp, dp, cb)
                else:
                    self.dst.put(sp, tmp, cb)
                    self.dst.replace(tmp, dp)
                if mtime:
                    self.dst.utime(dp, mtime)
            elif self.kind == "down":
                self.src.get(sp, tmp, cb)
                os.replace(tmp, dp)
                if mtime:
                    try:
                        os.utime(dp, (mtime, mtime))
                    except OSError:
                        pass
            else:                           # local -> local
                done = 0
                with open(sp, "rb") as fi, open(tmp, "wb") as fo:
                    while True:
                        chunk = fi.read(1 << 20)
                        if not chunk:
                            break
                        fo.write(chunk)
                        done += len(chunk)
                        cb(done)
                os.replace(tmp, dp)
                try:
                    shutil.copystat(sp, dp)
                except OSError:
                    pass
        except BaseException:
            try:
                if self.kind == "up":
                    self.dst.remove_quiet(tmp)
                elif os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:               # noqa: BLE001
                pass
            raise
        self._bytes += size
        self.progress.emit(name, idx, nfiles, self._bytes, self.total)


# --------------------------------------------------------------------------
# Mở file bằng chương trình ngoài
# --------------------------------------------------------------------------
def launch_default(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def find_editor():
    """Trình soạn thảo cho chức năng Sửa: Cài đặt > Notepad++ (tự tìm) > Notepad. Không tìm thấy -> None."""
    cfg = (_editor() or "").strip()
    if cfg and os.path.isfile(cfg):
        return cfg
    if IS_WIN:
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "ProgramW6432"):
            base = os.environ.get(env)
            if base:
                for sub in ("Notepad++", os.path.join("Programs", "Notepad++")):
                    p = os.path.join(base, sub, "notepad++.exe")
                    if os.path.isfile(p):
                        return p
        return shutil.which("notepad.exe") or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "notepad.exe")
    for name in ("gedit", "kate", "mousepad", "code", "nano"):
        p = shutil.which(name)
        if p:
            return p
    return None


def launch_edit(path):
    exe = find_editor()
    if exe:
        subprocess.Popen([exe, path])
    else:
        launch_default(path)


def launch_with(path, parent=None):
    """Windows: hộp thoại 'Mở bằng' của hệ thống. Nền tảng khác: chọn file chương trình."""
    if IS_WIN:
        subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", path])
        return
    exe, _ = QFileDialog.getOpenFileName(parent, T("pick_prog"))
    if exe:
        subprocess.Popen([exe, path])


# --------------------------------------------------------------------------
# Danh sách file + một khung
# --------------------------------------------------------------------------
class FileItem(QTreeWidgetItem):
    def __init__(self, e, path, icon, rights):
        super().__init__([sshcompat.display_name(e.name), "" if e.is_dir else human(e.size), fmt_time(e.mtime), rights])
        self.e, self.path = e, path
        self.setIcon(0, icon)
        self.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        tw = self.treeWidget()
        col = tw.sortColumn() if tw else 0
        asc = (tw.header().sortIndicatorOrder() == Qt.AscendingOrder) if tw else True
        a, b = self.e, other.e
        if a.name == "..":
            return asc
        if b.name == "..":
            return not asc
        if a.is_dir != b.is_dir:
            return a.is_dir == asc            # thư mục luôn nằm trên dù sắp xếp chiều nào
        if col == 1:
            return a.size < b.size
        if col == 2:
            return (a.mtime or 0) < (b.mtime or 0)
        if col == 3:
            return (a.mode or 0) < (b.mode or 0)
        return a.name.casefold() < b.name.casefold()


class FileTree(QTreeWidget):
    dropped = pyqtSignal(dict, str)

    def __init__(self, side):
        super().__init__()
        self.side = side
        self.setObjectName("files")
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setSortingEnabled(True)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setContextMenuPolicy(Qt.CustomContextMenu)

    def real_items(self):
        return [i for i in self.selectedItems() if i.e.name != ".."]

    def startDrag(self, actions):
        items = self.real_items()
        if not items:
            return
        md = QMimeData()
        md.setData(MIME, json.dumps({"side": self.side, "paths": [i.path for i in items]}).encode("utf-8"))
        if self.side == "local":
            md.setUrls([QUrl.fromLocalFile(i.path) for i in items])
        d = QDrag(self)
        d.setMimeData(md)
        d.exec_(Qt.CopyAction)

    def _payload(self, md):
        if md.hasFormat(MIME):
            try:
                p = json.loads(bytes(md.data(MIME)).decode("utf-8"))
            except ValueError:
                return None
            return p if p.get("side") != self.side else None      # kéo trong cùng khung: bỏ qua
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths:
                return {"side": "ext", "paths": paths}
        return None

    def dragEnterEvent(self, e):
        if self._payload(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        pl = self._payload(e.mimeData())
        if not pl:
            e.ignore()
            return
        it = self.itemAt(e.pos())
        dest = ""
        if it is not None and it.e.is_dir:
            dest = it.path
        e.setDropAction(Qt.CopyAction)
        e.accept()
        self.dropped.emit(pl, dest)


# --------------------------------------------------------------------------
# Tìm file (tương đối: * và ?, nhiều mẫu, không phân biệt hoa/thường mặc định)
# --------------------------------------------------------------------------
SEARCH_LIMIT = 10000
SEARCH_DEPTH = 30


def compile_patterns(text, case=False):
    """'tmp*.txt; *.log' -> [regex]. Mẫu không có * ? được hiểu là 'tên có chứa chuỗi này'."""
    out = []
    flags = re.DOTALL | (0 if case else re.IGNORECASE)
    for part in re.split(r"[;,\n]", text or ""):
        part = part.strip()
        if not part:
            continue
        if not any(c in part for c in "*?"):
            part = "*" + part + "*"
        rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in part)
        out.append(re.compile("^" + rx + "$", flags))
    return out


class Searcher(QThread):
    found = pyqtSignal(list)              # [(Entry, thư mục chứa, đường dẫn đầy đủ)]
    progress = pyqtSignal(int, int)       # số thư mục đã quét, số kết quả
    finished_search = pyqtSignal(bool, bool)   # (bị cắt do giới hạn, bị dừng)

    def __init__(self, fs, start, patterns, recursive=True, kind="all"):
        super().__init__()
        self.fs, self.start_path, self.patterns, self.recursive, self.kind = fs, start, patterns, recursive, kind
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        fs, hits, dirs, trunc = self.fs, 0, 0, False
        batch, last = [], time.time()
        queue = [(self.start_path, 0)]
        try:
            while queue and not self._stop and not trunc:
                path, depth = queue.pop(0)
                try:
                    ents = fs.listdir(path)
                except Exception:           # noqa: BLE001  (thư mục không đọc được -> bỏ qua)
                    if hasattr(fs, "alive") and not fs.alive():
                        break
                    continue
                dirs += 1
                for e in ents:
                    full = fs.join(path, e.name) if (path or fs.remote) else e.name
                    if e.is_dir and self.recursive and depth < SEARCH_DEPTH and not e.is_link:
                        queue.append((full, depth + 1))
                    if (self.kind == "file" and e.is_dir) or (self.kind == "dir" and not e.is_dir):
                        continue
                    if any(rx.match(e.name) for rx in self.patterns):
                        batch.append((e, path, full))
                        hits += 1
                        if hits >= SEARCH_LIMIT:
                            trunc = True
                            break
                now = time.time()
                if batch and (len(batch) >= 50 or now - last > 0.25):
                    self.found.emit(batch)
                    batch, last = [], now
                self.progress.emit(dirs, hits)
        finally:
            if batch:
                self.found.emit(batch)
            self.progress.emit(dirs, hits)
            self.finished_search.emit(trunc, self._stop)


class SearchDialog(QDialog):
    """Cửa sổ tìm file cho một khung (local hoặc máy chủ). Kết quả hiện dần; nhấp đúp để tới vị trí của file."""
    goto = pyqtSignal(str, str)           # (thư mục, tên file)
    copy_paths = pyqtSignal(object, list)  # (khung nguồn, [đường dẫn])

    def __init__(self, pane, parent=None):
        super().__init__(parent)
        self.pane = pane
        self.job = None
        self.setMinimumSize(720, 460)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        self.lbl_from = QLabel()
        lay.addWidget(self.lbl_from)
        row = QHBoxLayout()
        self.pat = QLineEdit()
        self.pat.setPlaceholderText(T("s_ph"))
        self.pat.returnPressed.connect(self.start)
        self.btn = QPushButton(T("s_start"))
        self.btn.setObjectName("primary")
        self.btn.clicked.connect(self._toggle)
        row.addWidget(self.pat, 1)
        row.addWidget(self.btn)
        lay.addLayout(row)
        opt = QHBoxLayout()
        self.cb_sub = QCheckBox(T("s_sub"))
        self.cb_sub.setChecked(True)
        self.cb_case = QCheckBox(T("s_case"))
        self.kind = QComboBox()
        for val, key in (("all", "s_all"), ("file", "s_files"), ("dir", "s_dirs")):
            self.kind.addItem(T(key), val)
        for w in (self.cb_sub, self.cb_case, self.kind):
            opt.addWidget(w)
        opt.addStretch(1)
        lay.addLayout(opt)
        hint = QLabel(T("s_hint"))
        hint.setObjectName("sftpinfo")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setObjectName("files")
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setHeaderLabels([T("col_name"), T("col_folder"), T("col_size"), T("col_mod")])
        hd = self.tree.header()
        hd.setStretchLastSection(True)
        hd.setMinimumSectionSize(40)
        for col, wd in ((0, 220), (1, 260), (2, 105), (3, 140)):
            hd.setSectionResizeMode(col, hd.Interactive)
            self.tree.setColumnWidth(col, wd)
        self.tree.setSortingEnabled(True)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._goto(it))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.tree, 1)
        self.status = QLabel("")
        self.status.setObjectName("sftpinfo")
        lay.addWidget(self.status)
        sc = QShortcut(QKeySequence("Return"), self.tree)
        sc.setContext(Qt.WidgetShortcut)
        sc.activated.connect(lambda: self.tree.currentItem() and self._goto(self.tree.currentItem()))
        self.retarget()

    def retarget(self):
        """Đặt lại thư mục gốc của lần tìm = thư mục đang mở của khung."""
        self.setWindowTitle(T("s_title", self.pane.title_plain))
        self.lbl_from.setText(T("s_from", self.pane.path or "/"))
        self.root = self.pane.path

    def _toggle(self):
        if self.job is not None:
            self.job.cancel()
        else:
            self.start()

    def start(self):
        pats = compile_patterns(self.pat.text(), self.cb_case.isChecked())
        if not pats or self.job is not None or self.pane.fs is None:
            return
        self.tree.clear()
        self.root = self.pane.path
        self.lbl_from.setText(T("s_from", self.root or "/"))
        job = Searcher(self.pane.fs, self.root, pats, self.cb_sub.isChecked(), self.kind.currentData())
        job.found.connect(self._on_found)
        job.progress.connect(lambda d, h: self.status.setText(T("s_scanning", d, h)))
        job.finished_search.connect(self._on_done)
        self.job = job
        self._counts = (0, 0)
        job.progress.connect(lambda d, h: setattr(self, "_counts", (d, h)))
        self.btn.setText(T("s_stop"))
        self.tree.setSortingEnabled(False)
        job.start()

    def _on_found(self, items):
        icon_dir = self.style().standardIcon(QStyle.SP_DirIcon)
        icon_file = self.style().standardIcon(QStyle.SP_FileIcon)
        for e, folder, full in items:
            it = SearchItem(e, folder, full, icon_dir if e.is_dir else icon_file)
            self.tree.addTopLevelItem(it)

    def _on_done(self, trunc, stopped):
        d, h = self._counts
        job, self.job = self.job, None
        self.tree.setSortingEnabled(True)
        self.btn.setText(T("s_start"))
        self.status.setText(T("s_stopped", h, d) if stopped else T("s_done", h, d, T("s_trunc", SEARCH_LIMIT) if trunc else ""))
        if job is not None:
            job.wait(2000)

    def _goto(self, it):
        self.goto.emit(it.folder, it.e.name)

    def _menu(self, pos):
        items = self.tree.selectedItems()
        if not items:
            return
        m = QMenu(self)
        files = [i for i in items if not i.e.is_dir]
        if files:
            m.addAction(T("m_open"), lambda: [self.pane.open_file.emit(self.pane, i.full, "default") for i in files])
            m.addAction(T("m_openwith"), lambda: [self.pane.open_file.emit(self.pane, i.full, "with") for i in files])
            m.addAction(T("m_edit"), lambda: [self.pane.open_file.emit(self.pane, i.full, "edit") for i in files])
        elif len(items) == 1:
            m.addAction(T("m_open"), lambda: self.goto.emit(items[0].full, ""))       # thư mục -> vào trong thư mục đó
        m.addSeparator()
        m.addAction(T("s_goto"), lambda: self._goto(items[0]))
        m.addAction(T("m_up") if self.pane.side == "local" else T("m_down"),
                    lambda: self.copy_paths.emit(self.pane, [i.full for i in items]))
        m.addAction(T("m_copypath"), lambda: QApplication.clipboard().setText("\n".join(i.full for i in items)))
        m.exec_(self.tree.viewport().mapToGlobal(pos))

    def stop(self):
        if self.job is not None:
            self.job.cancel()
            self.job.wait(3000)
            self.job = None

    def closeEvent(self, e):
        self.stop()
        super().closeEvent(e)

    def done(self, r):
        self.stop()
        super().done(r)


class SearchItem(QTreeWidgetItem):
    def __init__(self, e, folder, full, icon):
        super().__init__([e.name, folder or "/", "" if e.is_dir else human(e.size), fmt_time(e.mtime)])
        self.e, self.folder, self.full = e, folder, full
        self.setIcon(0, icon)
        self.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.e, other.e
        if col == 2:
            return a.size < b.size
        if col == 3:
            return (a.mtime or 0) < (b.mtime or 0)
        if col == 1:
            return self.folder.casefold() < other.folder.casefold()
        return a.name.casefold() < b.name.casefold()


ACCENT_LOCAL, ACCENT_REMOTE, MUTED = "#4c9aff", "#3ddc97", "#8b8f99"      # cùng màu với hai khối RDP | SSH ở Trang chủ


# --------------------------------------------------------------------------
# Thanh đường dẫn: các nút thư mục bấm để về thẳng cấp đó + ô gõ có Tab gợi ý như shell
# --------------------------------------------------------------------------
def split_crumbs(path, remote, win):
    """'/u01/tmp/abc' -> [('/', '/'), ('u01', '/u01'), ('tmp', '/u01/tmp'), ('abc', '/u01/tmp/abc')].
    Windows local: [('Máy tính', ''), ('C:\\', 'C:\\'), ('Users', 'C:\\Users'), ...]."""
    if remote or not win:
        out, cur = [("/", "/")], ""
        for part in [x for x in (path or "").split("/") if x]:
            cur += "/" + part
            out.append((part, cur))
        return out
    out = [(T("pc"), "")]
    if not path:
        return out
    drive, rest = ntpath.splitdrive(path)
    cur = drive + "\\"
    out.append((cur, cur))
    for part in [x for x in rest.replace("/", "\\").split("\\") if x]:
        cur = ntpath.join(cur, part)
        out.append((part, cur))
    return out


class _TabEdit(QLineEdit):
    tab_pressed = pyqtSignal()
    cancelled = pyqtSignal()
    focus_lost = pyqtSignal()

    def event(self, e):
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Tab and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.tab_pressed.emit()          # Tab không chuyển focus mà gợi ý đường dẫn
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.cancelled.emit()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.focus_lost.emit()


class _ClickArea(QWidget):
    clicked = pyqtSignal()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class PathBar(QFrame):
    navigate = pyqtSignal(str)

    def __init__(self, pane):
        super().__init__()
        self.setObjectName("pathbar")
        self.pane, self.path = pane, ""
        self._items = []                       # [(nút, nhãn ngăn cách | None, đường dẫn)]
        self._hidden = []
        self._ctoken = 0
        self._menu_open = False
        self.menu = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.crumbs = QWidget()
        self.crumbs.setMinimumWidth(1)        # đường dẫn dài không được làm cửa sổ/khối rộng ra: _fit sẽ ẩn bớt cấp bên trái
        self.setMinimumWidth(40)
        self.row = QHBoxLayout(self.crumbs)
        self.row.setContentsMargins(4, 1, 4, 1)
        self.row.setSpacing(0)
        self.more = QToolButton()
        self.more.setObjectName("crumb")
        self.more.setText("…")
        self.more.setToolTip(T("path_more"))
        self.more.clicked.connect(self._more_menu)
        self.more.hide()
        self.row.addWidget(self.more)
        self.area = _ClickArea()
        self.area.setCursor(Qt.IBeamCursor)
        self.area.setToolTip(T("path_edit"))
        self.area.setSizePolicy(self.area.sizePolicy().Expanding, self.area.sizePolicy().Preferred)
        self.area.setMinimumWidth(30)
        self.area.clicked.connect(self.start_edit)
        self.row.addWidget(self.area, 1)
        self.edit = _TabEdit()
        self.edit.setToolTip(T("path_edit"))
        self.edit.returnPressed.connect(self._commit)
        self.edit.tab_pressed.connect(self._complete)
        self.edit.cancelled.connect(self.end_edit)
        self.edit.focus_lost.connect(self._focus_lost)
        lay.addWidget(self.crumbs)
        lay.addWidget(self.edit)
        self.edit.hide()
        self.setFixedHeight(max(30, self.edit.sizeHint().height()))

    # ---- hiển thị các nút ----------------------------------------------------
    def set_path(self, path):
        self.path = path
        for btn, sep, _p in self._items:
            btn.deleteLater()
            if sep is not None:
                sep.deleteLater()
        self._items = []
        crumbs = split_crumbs(path, self.pane.side == "remote", IS_WIN)
        at = 1                                  # sau nút "…"
        for i, (label, full) in enumerate(crumbs):
            sep = None
            if i > 0 and not (i == 1 and crumbs[0][1] == "/"):
                sep = QLabel("›")
                sep.setStyleSheet(f"color:{MUTED}; padding:0 1px;")
                self.row.insertWidget(at, sep)
                at += 1
            btn = QToolButton()
            btn.setObjectName("crumb")
            btn.setText(label)
            btn.setToolTip(full or label)
            if i == len(crumbs) - 1:
                btn.setStyleSheet("font-weight:600;")
            btn.clicked.connect(lambda _=False, p=full: self.navigate.emit(p))
            self.row.insertWidget(at, btn)
            at += 1
            self._items.append((btn, sep, full))
        if not self.edit.isVisible():
            self.edit.setText(path)
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        """Hết chỗ thì ẩn bớt các cấp bên trái, gom vào nút '…'."""
        if not self._items:
            return
        for btn, sep, _p in self._items:
            btn.show()
            if sep is not None:
                sep.show()
        avail = self.width() - 8 - self.area.minimumWidth() - 30
        widths = [btn.sizeHint().width() + (sep.sizeHint().width() if sep is not None else 0) for btn, sep, _p in self._items]
        hide = 0
        while sum(widths[hide:]) > avail and hide < len(self._items) - 1:
            hide += 1
        self._hidden = [self._items[i][2] for i in range(hide)]
        for i in range(hide):
            self._items[i][0].hide()
            if self._items[i][1] is not None:
                self._items[i][1].hide()
        if hide and self._items[hide][1] is not None:
            self._items[hide][1].hide()
        self.more.setVisible(hide > 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.crumbs.isVisible():
            self._fit()

    def _more_menu(self):
        m = QMenu(self)
        for full in reversed(self._hidden):
            label = split_crumbs(full, self.pane.side == "remote", IS_WIN)[-1][0]
            m.addAction(label if full not in ("/", "") else (full or T("pc")), lambda p=full: self.navigate.emit(p))
        m.exec_(self.more.mapToGlobal(QPoint(0, self.more.height())))

    # ---- chế độ gõ -----------------------------------------------------------
    def start_edit(self, text=None):
        self.crumbs.hide()
        self.edit.show()
        self.edit.setText(self.path if text is None else text)
        self.edit.setFocus()
        self.edit.selectAll()

    def end_edit(self):
        if self.edit.isVisible():
            self.edit.hide()
            self.crumbs.show()
            self.edit.setText(self.path)
            QTimer.singleShot(0, self._fit)
            self.pane.tree.setFocus()

    def editing(self):
        return self.edit.isVisible()

    def _focus_lost(self):
        if not self._menu_open and self.edit.isVisible():
            self.end_edit()

    def _commit(self):
        t = self.edit.text().strip()
        self.edit.hide()
        self.crumbs.show()
        self.edit.setText(self.path)
        QTimer.singleShot(0, self._fit)
        self.pane.tree.setFocus()
        if t:
            self.navigate.emit(t)

    # ---- Tab: gợi ý thư mục như shell ----------------------------------------------
    def _sep(self, text):
        if self.pane.side == "remote" or not IS_WIN:
            return "/"
        return "\\" if "\\" in text or "/" not in text else "/"

    def _split(self, text):
        seps = "/" if (self.pane.side == "remote" or not IS_WIN) else "/\\"
        i = max(text.rfind(c) for c in seps)
        return ("", text) if i < 0 else (text[:i + 1], text[i + 1:])

    def _complete(self):
        pane = self.pane
        fs = pane.fs
        if fs is None:
            return
        text = self.edit.text()
        dirpart, prefix = self._split(text)
        base = dirpart or pane.path
        self._ctoken += 1
        tok = self._ctoken

        def work():
            b = base
            if b.startswith("~"):
                b = fs.home() + b[1:]
            return [e.name for e in fs.listdir(b) if e.is_dir]

        def done(names, err):
            if err is not None or tok != self._ctoken or self.edit.text() != text:
                return
            self.apply_completion(text, dirpart, prefix, names)
        run_async(work, done)

    def apply_completion(self, text, dirpart, prefix, names):
        ci = IS_WIN and self.pane.side == "local"
        low = prefix.casefold()
        m = sorted({n for n in names if (n.casefold().startswith(low) if ci else n.startswith(prefix))})
        if not m and not ci:
            m = sorted({n for n in names if n.casefold().startswith(low)})      # máy chủ không phân biệt hoa/thường
        if not prefix.startswith("."):
            m = [n for n in m if not n.startswith(".")]
        if not m:
            QApplication.beep()
            return
        sep = self._sep(text)
        if len(m) == 1:
            self._set_text(dirpart + m[0] + sep)
            return
        common = os.path.commonprefix(m)
        new = dirpart + common
        if new != text and len(common) > len(prefix):
            self._set_text(new)                  # có thêm phần chung -> điền luôn (lần Tab tiếp theo mới liệt kê)
        else:
            self._show_candidates(dirpart, m, sep)

    def _set_text(self, t):
        self.edit.setText(t)
        self.edit.setCursorPosition(len(t))

    def _show_candidates(self, dirpart, names, sep):
        m = QMenu(self)
        for n in names[:30]:
            m.addAction(n + sep, lambda n=n: self._pick(dirpart + n + sep))
        if len(names) > 30:
            m.addAction(T("path_more_n", len(names) - 30)).setEnabled(False)
        self.menu = m
        self._menu_open = True
        m.aboutToHide.connect(self._menu_hidden)
        m.popup(self.edit.mapToGlobal(QPoint(0, self.edit.height())))

    def _menu_hidden(self):
        def back():
            self._menu_open = False
            if self.edit.isVisible():
                self.edit.setFocus()
        QTimer.singleShot(0, back)

    def _pick(self, t):
        self._set_text(t)



class Pane(QFrame):
    error = pyqtSignal(str)
    status = pyqtSignal(str)
    dropped = pyqtSignal(object, dict, str)
    copy_other = pyqtSignal(object)            # F5 / nút: sao chép mục chọn sang khung bên kia
    open_file = pyqtSignal(object, str, str)   # (khung, đường dẫn, "default"|"with"|"edit")
    focused = pyqtSignal(object)
    search_requested = pyqtSignal(object)

    def __init__(self, side, name, sub, accent):
        super().__init__()
        self.setObjectName("block")                 # cùng kiểu khối bo góc như Trang chủ
        self.side, self.fs, self.path = side, None, ""
        self.title_plain = f"{name} · {sub}"
        self.show_hidden = True
        self._token = 0
        self.entries = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.title = QLabel(f"<span style='font-size:17px; font-weight:600; color:{accent}'>{name}</span>"
                            f"<span style='color:{MUTED}'>  ·  {sub}</span>")
        head.addWidget(self.title)
        head.addStretch(1)
        for sym, key, fn in (("🔍", "search", lambda: self.search_requested.emit(self)),
                             ("⬆", "up", self.go_up), ("⌂", "home", self.go_home), ("⟳", "refresh", self.refresh)):
            b = QToolButton()
            b.setText(sym)
            b.setToolTip(T(key))
            b.setFixedSize(28, 26)
            b.clicked.connect(lambda _=False, f=fn: f())
            head.addWidget(b)
        lay.addLayout(head)
        self.pathbar = PathBar(self)
        self.edit = self.pathbar.edit               # ô gõ đường dẫn (Tab gợi ý); chế độ thường hiện các nút thư mục
        self.pathbar.navigate.connect(lambda t: self.load(t))
        lay.addWidget(self.pathbar)
        self.tree = FileTree(side)
        cols = [T("col_name"), T("col_size"), T("col_mod"), T("col_rights")]
        self.tree.setHeaderLabels(cols)
        hd = self.tree.header()
        hd.setStretchLastSection(False)
        hd.setMinimumSectionSize(40)
        for col, wd in ((0, 260), (1, 80), (2, 130), (3, 80)):     # mọi cột đều kéo đổi độ rộng tự do
            hd.setSectionResizeMode(col, hd.Interactive)
            self.tree.setColumnWidth(col, wd)
        self._cols_user = False                  # người dùng đã tự chỉnh cột -> thôi tự giãn cột Tên theo độ rộng khung
        self._cols_auto = False
        hd.sectionResized.connect(self._col_resized)
        self.tree.viewport().installEventFilter(self)
        self.tree.setColumnHidden(3, side == "local")
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._activate(it))
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemSelectionChanged.connect(self._sel_changed)
        self.tree.dropped.connect(lambda pl, d: self.dropped.emit(self, pl, d))
        lay.addWidget(self.tree, 1)
        self.info = QLabel("")
        self.info.setObjectName("sftpinfo")
        lay.addWidget(self.info)
        self._shortcuts()
        self.tree.installEventFilter(self)

    # ---- phím tắt -----------------------------------------------------
    def _shortcuts(self):
        def sc(keys, fn):
            s = QShortcut(QKeySequence(keys), self.tree)
            s.setContext(Qt.WidgetWithChildrenShortcut)
            s.activated.connect(fn)
        sc("F2", self.rename)
        sc("Delete", self.delete)
        sc("F7", self.new_folder)
        sc("Shift+F4", self.new_file)
        sc("F5", lambda: self.copy_other.emit(self))
        sc("F4", lambda: self.open_selected("edit"))
        sc("Return", lambda: self.open_selected("default"))
        sc("Enter", lambda: self.open_selected("default"))
        sc("Backspace", self.go_up)
        sc("Alt+Up", self.go_up)
        sc("Ctrl+R", self.refresh)
        sc("Ctrl+L", self.pathbar.start_edit)
        sc("Ctrl+F", lambda: self.search_requested.emit(self))

    def eventFilter(self, obj, ev):
        if ev.type() == ev.FocusIn:
            self.focused.emit(self)
        elif ev.type() == ev.Resize and obj is self.tree.viewport():
            self._fit_name()
        return super().eventFilter(obj, ev)

    # ---- cột: cột Tên tự giãn lấp chỗ trống cho tới khi người dùng tự chỉnh độ rộng ----
    def _col_resized(self, _i, _old, _new):
        if not self._cols_auto:
            self._cols_user = True

    def _fit_name(self):
        if self._cols_user:
            return
        tr = self.tree
        others = sum(tr.columnWidth(c) for c in (1, 2, 3) if not tr.isColumnHidden(c))
        w = tr.viewport().width() - others
        if w >= 120 and w != tr.columnWidth(0):
            self._cols_auto = True
            tr.setColumnWidth(0, w)
            self._cols_auto = False

    # ---- tải danh sách ------------------------------------------------
    def set_fs(self, fs, start):
        self.fs = fs
        self.load(start)

    def _run(self, fn, ok, fail=None):
        def cb(r, e):
            if e is not None:
                (fail or self._fail)(e)
            else:
                ok(r)
        run_async(fn, cb)

    def _fail(self, e):
        self.error.emit(str(e) or e.__class__.__name__)

    def load(self, path, select=None):
        if self.fs is None:
            return
        self._token += 1
        tok = self._token
        fs = self.fs

        def work():
            pth = path
            if pth.startswith("~"):                     # ~ = thư mục home của máy đó
                pth = fs.home() + pth[1:]
            p = fs.norm(pth) if pth != "" else ""
            return p, fs.listdir(p)

        def ok(res):
            if tok != self._token:
                return
            self.path, ents = res
            self.entries = ents
            self._populate(select)
            bad = getattr(fs, "unparsed", None)
            if bad and not ents:
                self.error.emit(T("ftp_unparsed", "\n".join(bad[:3])))

        self._run(work, ok)

    def reveal(self, folder, name):
        """Mở thư mục folder và chọn file name (dùng từ kết quả tìm kiếm)."""
        self.load(folder, select=name)

    def refresh(self):
        sel = [i.e.name for i in self.tree.real_items()]
        self.load(self.path, sel[0] if sel else None)

    def _populate(self, select=None):
        st = self.style()
        icon_dir, icon_file = st.standardIcon(QStyle.SP_DirIcon), st.standardIcon(QStyle.SP_FileIcon)
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        fs = self.fs
        if self.path not in ("", "/"):
            up = FileItem(Entry("..", True), fs.parent(self.path), icon_dir, "")
            self.tree.addTopLevelItem(up)
        n = 0
        target = None
        for e in self.entries:
            if not self.show_hidden and e.name.startswith(".") and e.name != "..":
                continue
            rights = pystat.filemode(e.mode) if (self.side == "remote" and e.mode is not None) else ""
            it = FileItem(e, fs.join(self.path, e.name) if self.path != "" or fs.remote else e.name,
                          icon_dir if e.is_dir else icon_file, rights)
            self.tree.addTopLevelItem(it)
            n += 1
            if select and e.name == select:
                target = it
        self.tree.setSortingEnabled(True)
        self.pathbar.set_path(self.path)
        self.info.setText(T("items", n))
        if target is not None:
            self.tree.setCurrentItem(target)
            self.tree.scrollToItem(target)
        self.status.emit("")

    def set_hidden(self, on):
        self.show_hidden = on
        if self.fs is not None and self.entries:
            self._populate()

    def _sel_changed(self):
        items = self.tree.real_items()
        size = sum(i.e.size for i in items if not i.e.is_dir)
        self.info.setText(T("sel", self.tree.topLevelItemCount() - (1 if self._has_up() else 0), f"{len(items)} ({human(size)})")
                          if items else T("items", self.tree.topLevelItemCount() - (1 if self._has_up() else 0)))

    def _has_up(self):
        return any(self.tree.topLevelItem(i).e.name == ".." for i in range(self.tree.topLevelItemCount()))

    # ---- điều hướng ---------------------------------------------------
    def go_up(self):
        if self.fs is not None and self.path not in ("", "/"):
            old = self.fs.basename(self.path)
            self.load(self.fs.parent(self.path), select=old)

    def go_home(self):
        if self.fs is not None:
            self.load(self.fs.home())

    def _activate(self, it):
        if it.e.name == "..":
            self.go_up()
        elif it.e.is_dir:
            self.load(it.path)
        else:
            self.open_file.emit(self, it.path, "default")

    def open_selected(self, mode="default"):
        items = self.tree.real_items()
        if not items:
            cur = self.tree.currentItem()
            if cur is not None and cur.e.name == "..":
                self.go_up()
            return
        if len(items) == 1 and items[0].e.is_dir and mode == "default":
            self.load(items[0].path)
            return
        for it in items:
            if not it.e.is_dir:
                self.open_file.emit(self, it.path, mode)

    # ---- thao tác -----------------------------------------------------
    def _valid_name(self, name):
        return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name

    def _after(self, select=None):
        return lambda _r: self.load(self.path, select)

    def new_folder(self):
        if self.fs is None:
            return
        name, ok = QInputDialog.getText(self, T("new_dir_t"), T("new_dir_p"))
        name = name.strip()
        if not ok:
            return
        if not self._valid_name(name):
            self.error.emit(T("bad_name"))
            return
        fs, p = self.fs, self.fs.join(self.path, name)
        self._run(lambda: fs.mkdir(p), self._after(name))

    def new_file(self):
        if self.fs is None:
            return
        name, ok = QInputDialog.getText(self, T("new_file_t"), T("new_file_p"))
        name = name.strip()
        if not ok:
            return
        if not self._valid_name(name):
            self.error.emit(T("bad_name"))
            return
        fs, p = self.fs, self.fs.join(self.path, name)
        self._run(lambda: fs.touch(p), self._after(name))

    def rename(self):
        items = self.tree.real_items()
        if self.fs is None or len(items) != 1:
            return
        it = items[0]
        name, ok = QInputDialog.getText(self, T("rename_t"), T("rename_p"), text=it.e.name)
        name = name.strip()
        if not ok or name == it.e.name:
            return
        if not self._valid_name(name):
            self.error.emit(T("bad_name"))
            return
        fs, a, b = self.fs, it.path, self.fs.join(self.path, name)
        self._run(lambda: fs.rename(a, b), self._after(name))

    def delete(self):
        items = self.tree.real_items()
        if self.fs is None or not items:
            return
        names = "\n".join(("📁 " if i.e.is_dir else "📄 ") + i.e.name for i in items[:8]) + ("\n…" if len(items) > 8 else "")
        if QMessageBox.question(self, "RemoteTabs", T("del_q", len(items), names)) != QMessageBox.Yes:
            return
        fs, paths = self.fs, [i.path for i in items]

        def work():
            for p in paths:
                fs.remove_tree(p)
        self._run(work, self._after())

    def chmod(self):
        items = self.tree.real_items()
        if self.fs is None or not self.fs.remote or not items:
            return
        cur = oct((items[0].e.mode or 0) & 0o7777)[2:] if items[0].e.mode is not None else "644"
        text, ok = QInputDialog.getText(self, T("chmod_t"), T("chmod_p"), text=cur)
        if not ok:
            return
        try:
            mode = int(text.strip(), 8)
            assert 0 <= mode <= 0o7777
        except (ValueError, AssertionError):
            self.error.emit(T("bad_name"))
            return
        fs, paths = self.fs, [i.path for i in items]
        self._run(lambda: [fs.chmod(p, mode) for p in paths], self._after())

    def copy_path(self):
        items = self.tree.real_items()
        QApplication.clipboard().setText("\n".join(i.path for i in items) if items else self.path)

    def selected_paths(self):
        return [i.path for i in self.tree.real_items()]

    # ---- menu chuột phải ----------------------------------------------
    def _menu(self, pos):
        if self.fs is None:
            return
        it = self.tree.itemAt(pos)
        if it is not None and not it.isSelected():
            self.tree.clearSelection()
            it.setSelected(True)
            self.tree.setCurrentItem(it)
        items = self.tree.real_items()
        m = QMenu(self)
        one_file = len(items) == 1 and not items[0].e.is_dir
        if items:
            a = m.addAction(T("m_open"), lambda: self.open_selected("default"))
            a.setEnabled(bool(items))
            if any(not i.e.is_dir for i in items):
                m.addAction(T("m_openwith"), lambda: self.open_selected("with"))
                m.addAction(T("m_edit"), lambda: self.open_selected("edit"))
            m.addSeparator()
            m.addAction(T("m_up") if self.side == "local" else T("m_down"), lambda: self.copy_other.emit(self))
            m.addSeparator()
        m.addAction(T("m_newdir"), self.new_folder)
        m.addAction(T("m_newfile"), self.new_file)
        if items:
            r = m.addAction(T("m_rename"), self.rename)
            r.setEnabled(len(items) == 1)
            m.addAction(T("m_delete"), self.delete)
            if self.side == "remote":
                m.addAction(T("m_chmod"), self.chmod)
            m.addAction(T("m_copypath"), self.copy_path)
        m.addSeparator()
        m.addAction(T("m_selall"), self.tree.selectAll)
        m.addAction(T("search"), lambda: self.search_requested.emit(self))
        m.addAction(T("m_refresh"), self.refresh)
        _ = one_file
        m.exec_(self.tree.viewport().mapToGlobal(pos))


# --------------------------------------------------------------------------
# Trang tab SFTP
# --------------------------------------------------------------------------
import theme
SFTP_STYLE = theme.sftp_style(theme.DARK)


def set_palette(p):
    """Đổi bảng màu (sáng/tối); các tab SFTP đang mở gọi restyle() để áp lại."""
    global SFTP_STYLE, MUTED
    SFTP_STYLE = theme.sftp_style(p)
    MUTED = p["muted"]


class SftpWidget(QWidget):
    close_requested = pyqtSignal()
    _conn_done = pyqtSignal(object, object)

    def restyle(self):
        self.setStyleSheet(SFTP_STYLE)
        for pane in (self.local_pane, self.remote_pane):
            pane.pathbar.set_path(pane.path)
        self.update()

    def __init__(self, session, password, remote_cwd="", kind="sftp"):
        super().__init__()
        self.kind = kind if kind in ("sftp", "ftp", "ftps") else "sftp"
        self.s, self.password, self.remote_cwd = session, password, remote_cwd or ""
        self.cli = self.sftp = self.sftp_x = None
        self.fs = self.fsx = None
        self.job = None
        self._queue = []
        self._gen = 0
        self._tmpdirs = []
        self._watch = {}
        self._asking = False
        self._searches = {}
        self._alive = False
        self._busy_conn = False
        self.setObjectName("newpage")                # nền giống Trang chủ
        self.setStyleSheet(SFTP_STYLE)
        who = f'{session.get("user") or "?"}@{session["host"]}:{session["port"]}'
        self.who = who

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 12)
        lay.setSpacing(12)
        bar = QHBoxLayout()
        self.b_down = QPushButton(T("download"))
        self.b_down.setToolTip(T("download_tip"))
        self.b_up = QPushButton(T("upload"))
        self.b_up.setToolTip(T("upload_tip"))
        self.b_re = QPushButton(T("reconnect"))
        self.cb_hidden = QCheckBox(T("hidden"))
        self.cb_hidden.setChecked(True)
        self.lbl = QLabel("")
        self.b_down.clicked.connect(lambda: self.copy_between(self.remote_pane))
        self.b_up.clicked.connect(lambda: self.copy_between(self.local_pane))
        self.b_re.clicked.connect(self.connect_now)
        self.cb_hidden.toggled.connect(self._hidden)
        for w in (self.b_down, self.b_up, self.b_re, self.cb_hidden):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.lbl)
        lay.addLayout(bar)

        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(18)
        self.split.setChildrenCollapsible(False)
        self.local_pane = Pane("local", "LOCAL", T("local"), ACCENT_LOCAL)
        self.remote_pane = Pane("remote", self.kind.upper(), who, ACCENT_REMOTE)
        for p in (self.local_pane, self.remote_pane):
            p.error.connect(self._on_error)
            p.dropped.connect(self._on_drop)
            p.copy_other.connect(self.copy_between)
            p.open_file.connect(self._open_file)
            p.focused.connect(lambda pane: setattr(self, "_last", pane))
            p.search_requested.connect(self._open_search)
            self.split.addWidget(p)
        self._last = self.remote_pane
        self.split.setSizes([500, 500])
        lay.addWidget(self.split, 1)

        prow = QHBoxLayout()
        self.p_lbl = QLabel("")
        self.p_bar = QProgressBar()
        self.p_bar.setRange(0, 1000)
        self.p_cancel = QPushButton(T("cancel"))
        self.p_cancel.clicked.connect(self._cancel_job)
        prow.addWidget(self.p_lbl, 1)
        prow.addWidget(self.p_bar, 2)
        prow.addWidget(self.p_cancel)
        self.prow_w = QWidget()
        self.prow_w.setLayout(prow)
        prow.setContentsMargins(0, 0, 0, 0)
        self.prow_w.hide()
        lay.addWidget(self.prow_w)

        self._conn_done.connect(self._connected)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll_watch)
        self._timer.start(1500)
        self._noop = QTimer(self)                  # giữ kết nối FTP khỏi bị server ngắt vì rảnh
        self._noop.timeout.connect(self._keepalive)
        if self.kind != "sftp":
            self._noop.start(30000)

        self.local_pane.set_fs(LocalFS(), LocalFS().home())
        self.connect_now()

    def _keepalive(self):
        fs = self.fs
        if fs is not None and self.job is None and hasattr(fs, "ping") and not fs.dead:
            run_async(fs.ping, lambda r, e: None)

    # ---- giao diện lớp trang ------------------------------------------
    def focus_in(self):
        self._last.tree.setFocus()

    def _open_search(self, pane):
        if pane.fs is None:
            return
        dlg = self._searches.get(pane.side)
        if dlg is None:
            dlg = SearchDialog(pane, self)
            dlg.setWindowFlag(Qt.Window, True)
            dlg.goto.connect(lambda folder, name, p=pane: (p.reveal(folder, name), p.tree.setFocus()))
            dlg.copy_paths.connect(self._copy_found)
            self._searches[pane.side] = dlg
        else:
            dlg.retarget()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        dlg.pat.setFocus()
        dlg.pat.selectAll()

    def _copy_found(self, pane, paths):
        other = self.remote_pane if pane is self.local_pane else self.local_pane
        self._start(pane, other, paths, other.path)

    def shutdown(self):
        for d in list(self._searches.values()):
            d.stop()
            d.close()
        self._searches = {}
        self._gen += 1
        self._timer.stop()
        self._noop.stop()
        self._cancel_job()
        self._queue = []
        self._close_conn()
        for d in self._tmpdirs:
            shutil.rmtree(d, ignore_errors=True)
        self._tmpdirs = []

    def _close_conn(self):
        for f in (self.fs, self.fsx):
            try:
                if f:
                    f.close()
            except Exception:               # noqa: BLE001
                pass
        try:
            if self.cli:
                self.cli.close()
        except Exception:                   # noqa: BLE001
            pass
        self.cli = self.sftp = self.sftp_x = self.fs = self.fsx = None
        self._alive = False

    # ---- kết nối --------------------------------------------------------
    def connect_now(self):
        if self._busy_conn:
            return
        self._busy_conn = True
        self._close_conn()
        self._gen += 1
        gen = self._gen
        self.b_re.setEnabled(False)
        self.lbl.setText(T("connecting", self.who))
        s, pwd, kind = self.s, self.password, self.kind

        def work():
            if kind != "sftp":                  # FTP / FTPS: hai kết nối (thao tác + truyền file)
                mk = lambda: FtpFS(s["host"], s["port"], s.get("user") or "", pwd or "", secure=(kind == "ftps"))   # noqa: E731
                return None, mk(), mk()
            cli = sshcompat.connect(s["host"], int(s["port"]), username=s.get("user") or None, password=pwd or None,
                                    allow_agent=True, look_for_keys=True,
                                    **({"keyfile": s["keyfile"]} if s.get("keyfile") else {}))
            cli.get_transport().set_keepalive(30)
            first = sshcompat.open_sftp(cli)
            try:
                second = sshcompat.open_sftp(cli)
            except Exception:               # noqa: BLE001  (MFT/chroot hay chỉ cho 1 kênh SFTP: dùng chung kênh, không treo)
                second = first
            return cli, RemoteFS(first), RemoteFS(second)

        def run():
            try:
                res, err = work(), None
            except Exception as e:          # noqa: BLE001
                res, err = None, e
            self._conn_done.emit((gen, res), err)
        threading.Thread(target=run, daemon=True).start()

    def _connected(self, payload, err):
        self._busy_conn = False
        gen, res = payload
        if gen != self._gen:
            if res:
                for c in res:
                    try:
                        if c:
                            c.close()
                    except Exception:       # noqa: BLE001
                        pass
            return
        self.b_re.setEnabled(True)
        if err is not None:
            self.lbl.setText(T("conn_fail", err))
            return
        self.cli, self.fs, self.fsx = res
        self._alive = True
        self.lbl.setText(T("connected", self.who))
        start = self.remote_cwd
        fs = self.fs

        def pick():
            if start:
                e = fs.stat(start)
                if e is not None and e.is_dir:
                    return start
            return fs.home()
        run_async(pick, lambda r, e: self.remote_pane.set_fs(self.fs, r if e is None else "/"))

    def _hidden(self, on):
        self.local_pane.set_hidden(on)
        self.remote_pane.set_hidden(on)

    def _on_error(self, msg):
        if self.fs is not None and not self.fs.alive():
            self._alive = False
            self.lbl.setText(T("conn_lost") + (f"  [{msg}]" if msg else ""))
            return
        self.lbl.setText(T("err", msg))
        QMessageBox.warning(self, "RemoteTabs", T("err", msg))

    # ---- truyền file ------------------------------------------------------
    def copy_between(self, from_pane):
        paths = from_pane.selected_paths()
        if not paths:
            return
        other = self.remote_pane if from_pane is self.local_pane else self.local_pane
        self._start(from_pane, other, paths, other.path)

    def _on_drop(self, pane, payload, dest):
        side = payload["side"]
        paths = payload["paths"]
        dest_dir = dest or pane.path
        if pane is self.remote_pane and side in ("local", "ext"):
            self._start(self.local_pane, pane, paths, dest_dir)
        elif pane is self.local_pane and side == "remote":
            self._start(self.remote_pane, pane, paths, dest_dir)
        elif pane is self.local_pane and side == "ext":
            self._start(self.local_pane, pane, paths, dest_dir)

    def _start(self, src_pane, dst_pane, paths, dest_dir, force=False, on_done=None):
        if not paths or (self.fsx is None and (src_pane is self.remote_pane or dst_pane is self.remote_pane)):
            return
        if src_pane is self.local_pane and dst_pane is self.remote_pane:
            kind, sfs, dfs = "up", LocalFS(), self.fsx
        elif src_pane is self.remote_pane and dst_pane is self.local_pane:
            kind, sfs, dfs = "down", self.fsx, LocalFS()
        else:
            kind, sfs, dfs = "local", LocalFS(), LocalFS()
        job = Transfer(kind, sfs, dfs, paths, dest_dir, force, on_done)
        job.dst_pane = dst_pane
        self._queue.append(job)
        self._next_job()

    def _next_job(self):
        if self.job is not None or not self._queue:
            return
        job = self._queue.pop(0)
        self.job = job
        job.progress.connect(self._on_progress)
        job.conflict.connect(self._on_conflict)
        job.finished_job.connect(self._job_done)
        self.p_lbl.setText(T("xfer_scan"))
        self.p_bar.setValue(0)
        self.prow_w.show()
        job.start()

    def _cancel_job(self):
        if self.job is not None:
            self.job.cancel()

    def _on_progress(self, name, idx, n, done, total):
        if not name:
            return
        self.p_lbl.setText(T("xfer", name, idx, n))
        self.p_bar.setValue(int(1000 * done / total) if total else 0)

    def _on_conflict(self, info):
        job = self.sender()
        se, de = info["src"], info["dst"]
        box = QMessageBox(self)
        box.setWindowTitle(T("cf_title"))
        box.setIcon(QMessageBox.Question)
        box.setText(T("cf_text", info["name"], human(se.size), fmt_time(se.mtime), human(de.size), fmt_time(de.mtime)))
        btns = {}
        for key, role in (("replace", QMessageBox.YesRole), ("replace_all", QMessageBox.YesRole),
                          ("newer_all", QMessageBox.YesRole), ("skip", QMessageBox.NoRole),
                          ("skip_all", QMessageBox.NoRole), ("cancel", QMessageBox.RejectRole)):
            label = {"replace": T("cf_replace"), "replace_all": T("cf_replace_all"), "newer_all": T("cf_newer"),
                     "skip": T("cf_skip"), "skip_all": T("cf_skip_all"), "cancel": T("cancel")}[key]
            btns[box.addButton(label, role)] = key
        box.exec_()
        job.answer(btns.get(box.clickedButton(), "cancel"))

    def _job_done(self, job):
        self.job = None
        self.prow_w.hide()
        try:
            if job.errors:
                lines = "\n".join(f"{os.path.basename(p) if p else ''}: {m}" for p, m in job.errors[:10])
                QMessageBox.warning(self, "RemoteTabs", T("xfer_errors", len(job.errors), lines))
            self.lbl.setText(T("xfer_cancel") if job.cancelled else T("xfer_done", job.done_files, job.skipped))
            job.dst_pane.refresh()
        finally:
            if job.on_done:
                try:
                    job.on_done(job)
                except Exception:           # noqa: BLE001
                    pass
            job.wait(2000)
            self._next_job()

    # ---- mở file / sửa file từ xa -------------------------------------------
    def _open_file(self, pane, path, mode):
        if not pane.fs.remote:
            self._launch(path, mode)
            return
        tmpdir = tempfile.mkdtemp(prefix="rtsftp-")
        self._tmpdirs.append(tmpdir)
        name = posixpath.basename(path)
        local = os.path.join(tmpdir, name)
        self.lbl.setText(T("open_dl", name))

        def done(job):
            if job.errors or job.cancelled or not os.path.exists(local):
                return
            # theo dõi mọi kiểu mở (Mở / Mở bằng / Sửa): lưu file ở trình soạn thảo -> hỏi tải lên lại máy chủ
            self._watch[local] = {"remote": path, "sig": self._sig(local)}
            self.lbl.setText(T("edit_watch", name))
            self._launch(local, mode)
        self._start(self.remote_pane, self.local_pane, [path], tmpdir, force=True, on_done=done)

    def _launch(self, path, mode):
        try:
            if mode == "with":
                launch_with(path, self)
            elif mode == "edit" or (mode == "default" and _open_default() != "system"):
                launch_edit(path)               # mặc định mở bằng trình soạn thảo: không chạy file .sh/.bat/.exe
            else:
                launch_default(path)
        except Exception as e:              # noqa: BLE001
            QMessageBox.warning(self, "RemoteTabs", T("launch_fail", e))

    @staticmethod
    def _sig(p):
        try:
            st = os.stat(p)
            return (st.st_mtime, st.st_size)
        except OSError:
            return None

    def _poll_watch(self):
        if self._asking or self.job is not None:
            return
        for local, info in list(self._watch.items()):
            sig = self._sig(local)
            if sig is None or sig == info["sig"]:
                continue
            info["sig"] = sig
            self._asking = True
            try:
                yes = QMessageBox.question(self, "RemoteTabs", T("edit_changed", os.path.basename(local))) == QMessageBox.Yes
            finally:
                self._asking = False
            if yes and self.fsx is not None:
                rdir = posixpath.dirname(info["remote"])
                self._start(self.local_pane, self.remote_pane, [local], rdir, force=True,
                            on_done=lambda j: self.remote_pane.refresh())
            break
