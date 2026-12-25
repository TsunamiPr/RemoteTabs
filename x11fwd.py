# -*- coding: utf-8 -*-
"""
X11 forwarding cho SSH (paramiko) + quản lý X server portable (VcXsrv / Xming).

Luồng: ssh server mở kênh "x11" về client -> X11Relay nối kênh đó tới X server cục bộ,
thay cookie giả (gửi cho server) bằng cookie thật của X server ở gói thiết lập đầu tiên.
X server được chạy với -auth <file> nên máy lạ không kết nối vào cổng 6000+N được nếu không có cookie.
"""
import os
import sys
import time
import shlex
import socket
import struct
import atexit
import tempfile
import threading
import subprocess

IS_WIN = sys.platform == "win32"
COOKIE_NAME = b"MIT-MAGIC-COOKIE-1"

REL_CANDIDATES = [
    os.path.join("x11", "vcxsrv", "vcxsrv.exe"),
    os.path.join("x11", "VcXsrv", "vcxsrv.exe"),
    os.path.join("x11", "xming", "Xming.exe"),
    os.path.join("x11", "Xming", "Xming.exe"),
    os.path.join("x11", "vcxsrv.exe"),
    os.path.join("x11", "Xming.exe"),
]


class X11Error(Exception):
    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail))
        self.code = code
        self.detail = detail


# ---- định dạng xauth / giao thức X11 -----------------------------------------
def xauth_entry(cookie):
    """Một bản ghi .Xauthority: family=0xFFFF (wildcard), address/number rỗng."""
    def s(b):
        return struct.pack(">H", len(b)) + b
    return struct.pack(">H", 0xFFFF) + s(b"") + s(b"") + s(COOKIE_NAME) + s(cookie)


def _pad4(n):
    return (n + 3) & ~3


def rewrite_setup(buf, fake, real):
    """Xử lý gói thiết lập kết nối X11 đầu tiên. Trả về (đủ_dữ_liệu, buf_mới)."""
    if len(buf) < 12:
        return False, buf
    endian = {0x6C: "<", 0x42: ">"}.get(buf[0])
    if endian is None:
        return True, buf                                   # không phải X11 chuẩn, cứ chuyển tiếp
    n, d = struct.unpack(endian + "HH", buf[6:10])
    dstart = 12 + _pad4(n)
    total = dstart + _pad4(d)
    if len(buf) < total:
        return False, buf
    name, data = buf[12:12 + n], buf[dstart:dstart + d]
    if real and name == COOKIE_NAME and data == fake:
        buf = (buf[:8] + struct.pack(endian + "H", len(real)) + buf[10:dstart] +
               real + b"\0" * (_pad4(len(real)) - len(real)) + buf[total:])
    return True, buf


def parse_setup(buf):
    """(tên giao thức, dữ liệu xác thực) của gói thiết lập X11 đã đủ dữ liệu, hoặc None."""
    if len(buf) < 12:
        return None
    endian = {0x6C: "<", 0x42: ">"}.get(buf[0])
    if endian is None:
        return None
    n, d = struct.unpack(endian + "HH", buf[6:10])
    dstart = 12 + _pad4(n)
    if len(buf) < dstart + d:
        return None
    return buf[12:12 + n], buf[dstart:dstart + d]


class X11Relay:
    """Nối các kênh X11 do sshd mở tới X server cục bộ.
    report(code, detail): gọi (tối đa một lần cho mỗi nội dung) khi có sự cố để hiện trong terminal.
    code: 'unreach' | 'badcookie' | 'refused'."""

    def __init__(self, host, port, fake_cookie, real_cookie, report=None):
        self.host, self.port = host, port
        self.fake, self.real = fake_cookie, real_cookie
        self.report = report
        self._seen = set()

    def _note(self, code, detail=""):
        if self.report is None or (code, detail) in self._seen:
            return
        self._seen.add((code, detail))
        try:
            self.report(code, detail)
        except Exception:               # noqa: BLE001
            pass

    def handler(self, chan, _addr):
        threading.Thread(target=self._serve, args=(chan,), daemon=True).start()

    def _serve(self, chan):
        sock = None
        try:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=5)
            except OSError as e:
                self._note("unreach", "%s:%d (%s)" % (self.host, self.port - 6000, e))
                return
            sock.settimeout(None)
            buf = raw = b""
            while True:
                raw = buf
                done, buf = rewrite_setup(buf, self.fake, self.real)
                if done:
                    break
                d = chan.recv(65536)
                if not d:
                    return
                buf += d
            auth = parse_setup(raw)
            if auth is not None and self.real and (auth[0] != COOKIE_NAME or auth[1] != self.fake):
                self._note("badcookie", "none" if not auth[1] else "other")
            sock.sendall(buf)

            def up():          # X server -> ssh channel
                first = True
                try:
                    while True:
                        d = sock.recv(65536)
                        if not d:
                            break
                        if first:
                            first = False
                            if d[0] == 0:           # X server từ chối kết nối
                                n = d[1] if len(d) > 1 else 0
                                why = d[8:8 + n].decode("latin-1", "replace") if len(d) >= 8 else ""
                                self._note("refused", why)
                        chan.sendall(d)
                except Exception:       # noqa: BLE001
                    pass
                finally:
                    try:
                        chan.close()
                    except Exception:   # noqa: BLE001
                        pass
            threading.Thread(target=up, daemon=True).start()
            while True:        # ssh channel -> X server
                d = chan.recv(65536)
                if not d:
                    break
                sock.sendall(d)
        except Exception:               # noqa: BLE001
            pass
        finally:
            for c in (sock, chan):
                try:
                    if c:
                        c.close()
                except Exception:       # noqa: BLE001
                    pass


# ---- X server cục bộ -------------------------------------------------------------
def port_open(host, port, timeout=0.4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def port_taken(port):
    """Cổng 127.0.0.1:port đã có tiến trình lắng nghe chưa - kiểm tra bằng bind, KHÔNG kết nối vào X server
    (một kết nối chớp nhoáng vào X server có thể bị coi là client rồi thoát và làm nó reset)."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def find_xserver(configured="", app_dir=""):
    if configured:
        return configured if os.path.isfile(configured) else None
    cands = [os.path.join(app_dir, r) for r in REL_CANDIDATES] if app_dir else []
    for env, rel in (("ProgramFiles", r"VcXsrv\vcxsrv.exe"), ("ProgramFiles(x86)", r"Xming\Xming.exe"),
                     ("ProgramFiles", r"Xming\Xming.exe")):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, rel))
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def default_args(binary):
    a = ":{display} -multiwindow -clipboard -auth {auth}"
    if "vcxsrv" in os.path.basename(binary).lower():
        a += " -wgl"
    return a


def parse_display(spec):
    """'host:N[.S]' -> (host, 6000+N). Chỉ 'N' hoặc ':N' nghĩa là 127.0.0.1."""
    host, _, rest = spec.strip().rpartition(":")
    num = int(rest.split(".")[0] or 0)
    return (host or "127.0.0.1"), 6000 + num


class XTarget:
    def __init__(self, host, port, cookie, started, binary):
        self.host, self.port, self.cookie = host, port, cookie
        self.started, self.binary = started, binary

    @property
    def display(self):
        return "%s:%d" % (self.host, self.port - 6000)


class XServerManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.port = None
        self.cookie = None
        self.authfile = None
        self.binary = None
        # cookie "giả" dùng chung cho mọi phiên: tránh xung đột khi nhiều phiên cùng ghi ~/.Xauthority
        self.fake = os.urandom(16)
        self.logpath = None
        self.exit_info = None       # X server tự thoát bất ngờ: dict(code, after, tail, log)
        self._stopping = False
        atexit.register(self.stop)

    def take_exit_info(self):
        with self.lock:
            info, self.exit_info = self.exit_info, None
        return info

    def _log_tail(self, n=15):
        try:
            with open(self.logpath, "r", encoding="utf-8", errors="replace") as f:
                return "".join(f.readlines()[-n:]).strip()
        except Exception:               # noqa: BLE001
            return ""

    def _watch(self, proc, started):
        rc = proc.wait()
        if self._stopping or self.proc is not proc:
            return
        with self.lock:
            self.exit_info = {"code": rc, "after": time.time() - started,
                              "tail": self._log_tail(), "log": self.logpath}

    # ---- điều khiển thủ công (nút Start/Stop trên Trang chủ) ----
    def running(self):
        """X server do ứng dụng khởi chạy còn sống không (không chạm vào cổng X nên không gây reset)."""
        return bool(self.proc and self.proc.poll() is None)

    def status(self, display_override=""):
        """('ours'|'external'|'stopped', mô tả)"""
        if display_override:
            host, port = parse_display(display_override)
            return ("external", display_override) if port_open(host, port) else ("stopped", display_override)
        if self.running() and self.port:
            return "ours", "127.0.0.1:%d" % (self.port - 6000)
        if port_open("127.0.0.1", 6000):
            return "external", "127.0.0.1:0"
        return "stopped", ""

    def start(self, xserver_path="", args_template="", app_dir=""):
        """Chạy X server (chỉ khi người dùng bấm). Trả về XTarget."""
        with self.lock:
            if self.running():
                return XTarget("127.0.0.1", self.port, self.cookie, False, self.binary)
            binary = find_xserver(xserver_path, app_dir)
            if xserver_path and not binary:
                raise X11Error("badpath", xserver_path)
            if not binary:
                raise X11Error("noserver")
            return self._start(binary, args_template)

    def target(self, display_override=""):
        """Đích X server đang chạy - KHÔNG tự khởi động. Raise X11Error('notrunning') nếu chưa bật."""
        with self.lock:
            if display_override:
                host, port = parse_display(display_override)
                if not port_open(host, port):
                    raise X11Error("unreachable", display_override)
                return XTarget(host, port, None, False, None)
            if self.running() and self.port:
                return XTarget("127.0.0.1", self.port, self.cookie, False, self.binary)
            if port_open("127.0.0.1", 6000):               # X server khác đã chạy sẵn (không cookie)
                return XTarget("127.0.0.1", 6000, None, False, None)
            raise X11Error("notrunning")

    def prepare(self, xserver_path="", args_template="", display_override="", app_dir=""):
        with self.lock:
            if display_override:
                host, port = parse_display(display_override)
                if not port_open(host, port):
                    raise X11Error("unreachable", display_override)
                return XTarget(host, port, None, False, None)
            if self.running():
                return XTarget("127.0.0.1", self.port, self.cookie, False, self.binary)
            binary = find_xserver(xserver_path, app_dir)
            if xserver_path and not binary:
                raise X11Error("badpath", xserver_path)
            if binary:
                return self._start(binary, args_template)
            if port_open("127.0.0.1", 6000):               # đã có X server tự chạy sẵn
                return XTarget("127.0.0.1", 6000, None, False, None)
            raise X11Error("noserver")

    def _start(self, binary, args_template):
        self._stopping = False
        n = next((i for i in range(0, 30) if not port_taken(6000 + i)), None)
        if n is None:
            raise X11Error("startfail", "no free display")
        cookie = os.urandom(16)
        auth = os.path.join(tempfile.gettempdir(), "remotetabs-xauth-%d-%d-%d" % (os.getpid(), n, int(time.time()) % 100000))
        with open(auth, "wb") as f:
            f.write(xauth_entry(cookie))
        tmpl = args_template.strip() or default_args(binary)
        args = [binary] + [t.format(display=n, auth=auth) for t in shlex.split(tmpl)]
        kw = {"creationflags": 0x08000000} if IS_WIN else {"start_new_session": True}
        # Các client nội bộ của VcXsrv/Xming (window manager, clipboard) kết nối lại chính X server này và đọc cookie
        # từ biến XAUTHORITY (mặc định %USERPROFILE%\\.Xauthority, KHÔNG phải file -auth) -> "Invalid MIT-MAGIC-COOKIE-1 key"
        # rồi server tự thoát. Trỏ XAUTHORITY về đúng file cookie của ta.
        kw["env"] = dict(os.environ, XAUTHORITY=auth)
        self.logpath = os.path.join(tempfile.gettempdir(), "remotetabs-xserver-%d.log" % os.getpid())
        try:
            logf = open(self.logpath, "wb")
            logf.write(("# %s\n" % " ".join(args)).encode("utf-8", "replace"))
            logf.flush()
        except OSError:
            logf = subprocess.DEVNULL
        try:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=logf,
                                    stderr=subprocess.STDOUT, **kw)
        except OSError as e:
            raise X11Error("startfail", str(e))
        finally:
            if logf is not subprocess.DEVNULL:
                logf.close()                # tiến trình con giữ handle riêng
        t0 = time.time()
        deadline = t0 + 12
        while time.time() < deadline:
            rc = proc.poll()
            if rc is not None:
                self._rm(auth)
                tail = self._log_tail()
                raise X11Error("startfail", "exit code %s%s" % (rc, ("\n" + tail) if tail else ""))
            # sẵn sàng khi cổng đã bị chiếm (bind thất bại); chỉ sau 3 giây mới thử kết nối thật
            if port_taken(6000 + n) or (time.time() - t0 > 3 and port_open("127.0.0.1", 6000 + n)):
                self.proc, self.port, self.cookie, self.authfile, self.binary = \
                    proc, 6000 + n, cookie, auth, binary
                threading.Thread(target=self._watch, args=(proc, time.time()), daemon=True).start()
                return XTarget("127.0.0.1", 6000 + n, cookie, True, binary)
            time.sleep(0.15)
        proc.terminate()
        self._rm(auth)
        raise X11Error("startfail", "timeout waiting for port %d" % (6000 + n))

    @staticmethod
    def _rm(path):
        try:
            os.remove(path)
        except OSError:
            pass

    @staticmethod
    def _kill_tree(p):
        """Diệt cả cây tiến trình (VcXsrv/Xming có thể chạy tiến trình con; terminate() thường chỉ diệt tiến trình ngoài
        nên bản cũ vẫn sống, giữ cổng 600N và làm lần bật sau lỗi 'another window manager is running')."""
        if IS_WIN:
            try:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                               timeout=8, creationflags=0x08000000)
            except Exception:           # noqa: BLE001
                pass
        else:
            try:
                os.killpg(p.pid, 9)
            except Exception:           # noqa: BLE001
                pass
        try:
            if p.poll() is None:
                p.kill()
        except Exception:               # noqa: BLE001
            pass
        try:
            p.wait(5)
        except Exception:               # noqa: BLE001
            pass

    def stop(self):
        self._stopping = True
        p, self.proc = self.proc, None
        port, self.port = self.port, None
        if p is not None:
            self._kill_tree(p)
            if port:                    # chờ hệ điều hành nhả cổng để lần bật sau dùng lại được
                end = time.time() + 5
                while time.time() < end and port_taken(port):
                    time.sleep(0.1)
        if self.authfile:
            self._rm(self.authfile)
            self.authfile = None
