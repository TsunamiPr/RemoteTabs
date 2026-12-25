# -*- coding: utf-8 -*-
"""
Đọc file .rdp (định dạng của mstsc / CyberArk PSM...) và đăng ký "Open with" cho .rdp (HKCU, không cần Admin).

Mỗi dòng .rdp: `khoá:kiểu:giá trị` với kiểu s (chuỗi), i (số), b (nhị phân). Khoá không phân biệt hoa thường.
"""
import os
import re
import sys

LINE = re.compile(r"^\s*([^:]+?)\s*:\s*([sib])\s*:(.*)$", re.I)


def decode(raw):
    """File .rdp do mstsc/CyberArk tạo thường là UTF-16 LE có BOM; một số là UTF-8."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "replace")
    if len(raw) > 1 and raw[1:2] == b"\x00":            # UTF-16 LE không BOM
        return raw.decode("utf-16-le", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def parse_text(text):
    out = {}
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = LINE.match(line)
        if not m:
            continue
        key, typ, val = m.group(1).strip().lower(), m.group(2).lower(), m.group(3)
        if typ == "i":
            try:
                out[key] = int(val.strip())
            except ValueError:
                continue
        elif typ == "s":
            out[key] = val.strip("\r\n")
        # kiểu b (vd. password 51:b:...) bỏ qua: là blob DPAPI của mstsc, không dùng lại được
    return out


def read_file(path):
    with open(path, "rb") as f:
        return parse_text(decode(f.read()))


def split_address(addr, default_port=3389):
    """'host', 'host:3390', '[::1]:3390' -> (host, port)"""
    addr = (addr or "").strip()
    if addr.startswith("["):
        host, _, rest = addr[1:].partition("]")
        return host, int(rest[1:]) if rest[1:].isdigit() else default_port
    if addr.count(":") == 1:
        host, _, port = addr.partition(":")
        if port.isdigit():
            return host, int(port)
    return addr, default_port


def to_session(d, path=""):
    """Từ dict đã parse tạo 'phiên' tạm thời (không lưu vào sessions.json). Raise ValueError nếu thiếu địa chỉ."""
    addr = d.get("full address") or d.get("alternate full address") or ""
    if not addr:
        raise ValueError("full address")
    host, port = split_address(addr, int(d.get("server port", 3389) or 3389))
    user = d.get("username", "") or ""
    dom = d.get("domain", "") or ""
    if dom and user and "\\" not in user and "@" not in user:
        user = dom + "\\" + user
    keep = ("alternate shell", "shell working directory", "gatewayhostname", "gatewayusagemethod",
            "gatewayprofileusagemethod", "gatewaycredentialssource", "authentication level",
            "enablecredsspsupport", "negotiate security layer", "loadbalanceinfo",
            "redirectclipboard", "redirectdrives", "redirectprinters", "redirectsmartcards",
            "prompt for credentials", "promptcredentialonce")
    return {"proto": "rdp", "host": host, "port": port, "user": user, "pwd": "",
            "name": os.path.splitext(os.path.basename(path))[0] if path else "",
            "folder": "", "transient": True, "rdp_file": path,
            "rdp": {k: d[k] for k in keep if k in d}}


def load_session(path):
    return to_session(read_file(path), path)


# ---- "Open with" cho .rdp (Windows, HKCU) -------------------------------------
PROGID = "RemoteTabs.rdp"


def register_open_with(exe, unregister=False):
    """Thêm RemoteTabs vào danh sách 'Mở bằng' của .rdp (không đổi ứng dụng mặc định). Trả về True nếu xong."""
    if sys.platform != "win32":
        return False
    import winreg
    base = r"Software\\Classes"
    app_key = base + r"\\Applications\\" + os.path.basename(exe)
    keys = [app_key, base + "\\" + PROGID]
    if unregister:
        def rm(path):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                    while True:
                        try:
                            sub = winreg.EnumKey(k, 0)
                        except OSError:
                            break
                        rm(path + "\\" + sub)
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except OSError:
                pass
        for k in keys:
            rm(k)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + r"\\.rdp\\OpenWithProgids", 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, PROGID)
        except OSError:
            pass
    else:
        cmd = '"%s" "%%1"' % exe
        for k in keys:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k + r"\\shell\\open\\command") as c:
                winreg.SetValueEx(c, "", 0, winreg.REG_SZ, cmd)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, app_key) as k:
            winreg.SetValueEx(k, "FriendlyAppName", 0, winreg.REG_SZ, "RemoteTabs")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, app_key + r"\\SupportedTypes") as k:
            winreg.SetValueEx(k, ".rdp", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + PROGID) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "RDP file (RemoteTabs)")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\\.rdp\\OpenWithProgids") as k:
            winreg.SetValueEx(k, PROGID, 0, winreg.REG_NONE, b"")
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED
    except Exception:
        pass
    return True
