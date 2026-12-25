# -*- coding: utf-8 -*-
"""
Kết nối SSH có tự thử lại với thuật toán cũ.

paramiko bản mới (4.x/5.x) bỏ host key kiểu `ssh-rsa` (chữ ký SHA-1) và `ssh-dss`, nên máy Linux đời cũ chỉ có
host key đó sẽ báo "Incompatible ssh peer (no acceptable host key)". Khi gặp lỗi này, module bật thêm `ssh-rsa`
(SHA-1, chỉ dùng để xác thực host key của máy chủ cũ) rồi kết nối lại.
"""
import os
import sys
import paramiko


def enable_tolerant_names():
    """Tên file không phải UTF-8 (máy chủ dùng bảng mã cũ) làm paramiko báo "'utf-8' codec can't decode byte ...".
    Giải mã/mã hoá với errors="surrogateescape": byte lạ được giữ nguyên và gửi lại đúng như cũ khi thao tác."""
    from paramiko import util
    if getattr(util, "_rt_tolerant", False):
        return

    def u(s, encoding="utf8"):
        if isinstance(s, bytes):
            return s.decode(encoding, "surrogateescape")
        if isinstance(s, str):
            return s
        raise TypeError(f"Expected unicode or bytes, got {type(s)}")

    def b(s, encoding="utf8"):
        if isinstance(s, bytes):
            return s
        if isinstance(s, str):
            return s.encode(encoding, "surrogateescape")
        raise TypeError(f"Expected unicode or bytes, got {type(s)}")

    old_u, old_b = util.u, util.b
    for name, mod in list(sys.modules.items()):
        if name.startswith("paramiko") and mod is not None:
            if getattr(mod, "u", None) is old_u:
                mod.u = u
            if getattr(mod, "b", None) is old_b:
                mod.b = b
    util.u, util.b = u, b
    try:                                    # longname gửi đi (phía máy chủ giả/kiểm thử) và tên trả về ở phía client
        from paramiko import sftp_attr, sftp_client
        sftp_attr.SFTPAttributes.asbytes = lambda self: str(self).encode("utf-8", "surrogateescape")
        def _to_unicode(s):
            try:
                return s.encode("ascii")
            except (UnicodeError, AttributeError):
                return s.decode("utf-8", "surrogateescape")
        sftp_client._to_unicode = _to_unicode
    except Exception:                       # noqa: BLE001
        pass
    util._rt_tolerant = True


def display_name(name):
    """Tên để hiển thị: byte không phải UTF-8 hiện theo cp1252 thay vì ký tự lỗi/crash Qt."""
    try:
        name.encode("utf-8")
        return name
    except UnicodeEncodeError:
        raw = name.encode("utf-8", "surrogateescape")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("cp1252", "replace")


enable_tolerant_names()


def enable_legacy_rsa():
    """Cho phép host key `ssh-rsa` (SHA-1) — nhận được từ máy chủ cũ. Trả về True nếu đã bật."""
    try:
        from cryptography.hazmat.primitives import hashes
        from paramiko.transport import Transport
    except Exception:       # noqa: BLE001
        return False

    class LegacyRSAKey(paramiko.RSAKey):
        HASHES = dict(paramiko.RSAKey.HASHES, **{"ssh-rsa": hashes.SHA1})

    try:
        Transport._key_info["ssh-rsa"] = LegacyRSAKey
        if "ssh-rsa" not in Transport._preferred_keys:
            Transport._preferred_keys = tuple(Transport._preferred_keys) + ("ssh-rsa",)
        return True
    except Exception:       # noqa: BLE001
        return False


def _is_hostkey_error(e):
    t = str(e).lower()
    return "no acceptable host key" in t


HINT = ("Máy chủ chỉ cung cấp host key kiểu cũ mà thư viện SSH không hỗ trợ (ví dụ ssh-dss). "
        "Trên máy chủ, thêm host key hiện đại (ssh-keygen -A rồi khởi động lại sshd) hoặc nâng cấp OpenSSH.")


def new_client():
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    return cli


TIMEOUT = lambda: 30      # noqa: E731  (app.py gán: số giây chờ trong Cài đặt)


def set_timeout_getter(fn):
    global TIMEOUT
    TIMEOUT = fn


def _timeouts():
    try:
        t = max(5, int(TIMEOUT()))
    except Exception:       # noqa: BLE001
        t = 30
    return dict(timeout=t, banner_timeout=t + 15, auth_timeout=t + 15)


def _auth_kbd(cli, user, password):
    """Máy chủ chỉ cho keyboard-interactive (nhiều MFT/PAM): trả mật khẩu cho mọi câu hỏi (WinSCP làm tương tự)."""
    t = cli.get_transport()

    def handler(_title, _instr, prompts):
        return [password for _ in prompts]
    t.auth_interactive(user, handler)


class KeyError_(paramiko.SSHException):
    pass


def load_key(path, passphrase=None):
    """Đọc private key (OpenSSH hoặc PEM; RSA/ECDSA/Ed25519). Key có passphrase mà thiếu/sai -> PasswordRequiredException / SSHException."""
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise KeyError_(f"Không thấy file private key: {path}")
    try:
        return _load_key(path, passphrase)
    except (TypeError, ValueError) as e:     # cryptography: thiếu / sai passphrase của key OpenSSH
        msg = str(e).lower()
        if passphrase:
            raise KeyError_("Sai passphrase của private key (hoặc file key không hợp lệ)")
        if any(k in msg for k in ("password", "decrypt", "passphrase", "encrypted")):
            raise paramiko.PasswordRequiredException(str(e))
        raise KeyError_(f"Không đọc được private key ({e}). Cần định dạng OpenSSH/PEM (key .ppk của PuTTY: "
                        f"đổi bằng PuTTYgen → Conversions → Export OpenSSH key)")


def _load_key(path, passphrase):
    try:
        if hasattr(paramiko.PKey, "from_path"):
            return paramiko.PKey.from_path(path, passphrase.encode("utf-8") if passphrase else None)
        last = None                      # paramiko cũ (< 3.2): thử lần lượt từng loại key
        for cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
            try:
                return cls.from_private_key_file(path, passphrase or None)
            except paramiko.PasswordRequiredException:
                raise
            except paramiko.SSHException as e:
                last = e
        raise last
    except paramiko.PasswordRequiredException:
        raise
    except paramiko.SSHException as e:
        if "private key file is encrypted" in str(e).lower() or "passphrase" in str(e).lower():
            raise paramiko.PasswordRequiredException(str(e))
        raise KeyError_(f"Không đọc được private key ({e}). Cần định dạng OpenSSH/PEM (key .ppk của PuTTY: "
                        f"đổi bằng PuTTYgen → Conversions → Export OpenSSH key)")


def key_encrypted(path):
    """True nếu key cần passphrase. Ném KeyError_ nếu file hỏng / không đọc được."""
    try:
        load_key(path)
        return False
    except paramiko.PasswordRequiredException:
        return True


def _connect_once(host, port, kw):
    cli = new_client()
    kw = dict(kw)
    keyfile = kw.pop("keyfile", None)
    if keyfile:                          # đăng nhập bằng private key: `password` (nếu có) là passphrase của key
        kw["pkey"] = load_key(keyfile, kw.pop("password", None))
        kw["allow_agent"] = False
        kw["look_for_keys"] = False
    pwd = kw.get("password")
    if pwd:                              # có mật khẩu: không thử agent/khoá riêng (mỗi khoá thử là một lần xác thực, MFT hay ngắt/chậm)
        kw.setdefault("allow_agent", False)
        kw.setdefault("look_for_keys", False)
    kw = {**_timeouts(), **kw}
    try:
        cli.connect(host, port=port, **kw)
        return cli
    except paramiko.AuthenticationException:
        # thử lại bằng keyboard-interactive nếu máy chủ cho phép
        if not pwd or not kw.get("username"):
            cli.close()
            raise
        try:
            t = cli.get_transport()
            if t is None or not t.is_active():
                raise
            _auth_kbd(cli, kw["username"], pwd)
            if t.is_authenticated():
                return cli
        except paramiko.SSHException:
            pass
        cli.close()
        raise
    except BaseException:
        cli.close()
        raise


def _explain(e):
    import socket
    if isinstance(e, (socket.timeout, TimeoutError)):
        return paramiko.SSHException("Hết thời gian chờ khi kết nối TCP tới máy chủ (kiểm tra địa chỉ/cổng/tường lửa, "
                                     "hoặc tăng “Thời gian chờ kết nối” trong Cài đặt)")
    t = str(e)
    if any(k in t.lower() for k in ("banner", "timed out", "timeout", "no existing session")):
        return paramiko.SSHException(f"{t}. Máy chủ phản hồi chậm (banner/xác thực): tăng “Thời gian chờ kết nối” trong Cài đặt")
    return e


def connect(host, port, **kw):
    """Trả về SSHClient đã kết nối; tự bật ssh-rsa (SHA-1) và thử lại nếu máy chủ cũ."""
    try:
        return _connect_once(host, port, kw)
    except paramiko.SSHException as e:
        if not _is_hostkey_error(e):
            raise _explain(e)
        if not enable_legacy_rsa():
            raise paramiko.SSHException(f"{e}. {HINT}")
    except (OSError, EOFError) as e:
        raise _explain(e)
    try:
        return _connect_once(host, port, kw)
    except paramiko.SSHException as e:
        if _is_hostkey_error(e):
            raise paramiko.SSHException(f"{e}. {HINT}")
        raise _explain(e)


def open_sftp(cli, timeout=None):
    """Mở thêm một kênh SFTP; máy chủ từ chối hoặc không trả lời trong `timeout` giây -> ném lỗi (không treo)."""
    t = cli.get_transport()
    timeout = timeout or _timeouts()["timeout"]
    chan = t.open_session(timeout=timeout)
    chan.settimeout(timeout)
    chan.invoke_subsystem("sftp")
    sftp = paramiko.SFTPClient(chan)
    chan.settimeout(None)
    return sftp
