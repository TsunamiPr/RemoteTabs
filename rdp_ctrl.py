# -*- coding: utf-8 -*-
"""
Tạo control RDP gốc của Windows (mstscax.dll) cho QAxWidget, có chẩn đoán chi tiết.

Thứ tự thử:  override do người dùng đặt  ->  CLSID (mới -> cũ)  ->  ProgID
Nếu vẫn thất bại và có đường dẫn DLL: đăng ký DLL đó cho riêng user hiện tại
(không cần quyền Admin) rồi thử lại.

CLSID lấy từ tài liệu Microsoft Learn (mục termserv, "MsRdpClientNNotSafeForScripting").
"""
import os
import sys
import ctypes
import platform

IS_WIN = sys.platform == "win32"

RDP_CLASSES = [
    ("MsRdpClient12", "{3F859AA3-C2D4-4FAA-B0E4-FD0C9C4E5E3A}"),
    ("MsRdpClient11", "{1DF7C823-B2D4-4B54-975A-F2AC5D7CF8B8}"),
    ("MsRdpClient10", "{A0C63C30-F08D-4AB4-907C-34905D770C7D}"),
    ("MsRdpClient9", "{8B918B82-7985-4C24-89DF-C33AD2BBFBCD}"),
    ("MsRdpClient8", "{A3BC03A0-041D-42E3-AD22-882B7865C9C5}"),
    ("MsRdpClient7", "{54D38BF7-B1EF-4479-9674-1BD6EA465258}"),
    ("MsRdpClient6", "{D2EA46A7-C2BF-426B-AF24-E19C44456399}"),
    ("MsRdpClient5", "{4EB2F086-C818-447E-B32C-C51CE2B30D31}"),
    ("MsTscAx", "{A41A4187-5A86-4E26-B40A-856F9035D9CB}"),
]
PROGIDS = ["MsTscAx.%sNotSafeForScripting" % n for n, _ in RDP_CLASSES]

HINTS = {
    "vi": [
        "Nếu mọi CLSID đều 'không đăng ký': mstscax.dll chưa được đăng ký. Mở CMD bằng Admin chạy "
        "regsvr32 %SystemRoot%\\System32\\mstscax.dll, hoặc đặt đường dẫn DLL trong Cài đặt "
        "(ứng dụng sẽ đăng ký cho riêng user hiện tại, không cần Admin).",
        "Nếu chỉ đăng ký ở 32-bit view nhưng Python/EXE là 64-bit (hoặc ngược lại): lệch kiến trúc, "
        "dùng Python cùng kiến trúc với DLL đã đăng ký.",
        "Nếu CLSID đã đăng ký mà vẫn FAIL: gửi nguyên báo cáo này để phân tích thêm.",
    ],
    "en": [
        "If every CLSID is 'not registered': mstscax.dll is not registered. Run, from an elevated CMD, "
        "regsvr32 %SystemRoot%\\System32\\mstscax.dll, or set the DLL path in Settings "
        "(the app registers it for the current user only, no admin needed).",
        "If it is registered only in the 32-bit view while Python/EXE is 64-bit (or vice versa): "
        "architecture mismatch, use a Python build matching the registered DLL.",
        "If a CLSID is registered but still FAILs: send this whole report for further analysis.",
    ],
}


def normalize_spec(spec):
    """Chuẩn hoá chuỗi người dùng nhập: GUID (có/không ngoặc) -> {GUID}; còn lại coi là ProgID."""
    s = (spec or "").strip()
    if not s:
        return ""
    bare = s.strip("{}")
    if len(bare) == 36 and bare.count("-") == 4:
        return "{" + bare.upper() + "}"
    return s


def default_dll_paths():
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return [os.path.join(root, "System32", "mstscax.dll"),
            os.path.join(root, "SysWOW64", "mstscax.dll")]


def registry_servers(clsid):
    """{'64-bit view': path|None, '32-bit view': path|None} cho HKCR\\CLSID\\{..}\\InprocServer32."""
    out = {"64-bit view": None, "32-bit view": None}
    if not IS_WIN:
        return out
    import winreg
    for label, flag in (("64-bit view", winreg.KEY_WOW64_64KEY),
                        ("32-bit view", winreg.KEY_WOW64_32KEY)):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                                "CLSID\\%s\\InprocServer32" % clsid, 0,
                                winreg.KEY_READ | flag) as k:
                out[label] = winreg.QueryValueEx(k, "")[0]
        except OSError:
            pass
    return out


def register_per_user(dll_path):
    """Đăng ký DLL COM vào HKCU\\Software\\Classes bằng cách chuyển hướng HKCR trong tiến trình này
    (RegOverridePredefKey) rồi gọi DllRegisterServer. Trả về (ok, thông điệp)."""
    if not IS_WIN:
        return False, "not Windows"
    if not os.path.isfile(dll_path):
        return False, "file not found: %s" % dll_path
    import winreg
    adv = ctypes.windll.advapi32
    adv.RegOverridePredefKey.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    adv.RegOverridePredefKey.restype = ctypes.c_long
    hkcr = ctypes.c_void_p(-2147483648)               # HKEY_CLASSES_ROOT (0x80000000, mở rộng dấu)
    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes")
    try:
        rc = adv.RegOverridePredefKey(hkcr, ctypes.c_void_p(int(key)))
        if rc != 0:
            return False, "RegOverridePredefKey failed (%d)" % rc
        try:
            dll = ctypes.WinDLL(dll_path)
            dll.DllRegisterServer.restype = ctypes.c_long
            hr = dll.DllRegisterServer()
            if hr != 0:
                return False, "DllRegisterServer returned 0x%08X" % (hr & 0xFFFFFFFF)
            return True, "registered for current user"
        finally:
            adv.RegOverridePredefKey(hkcr, None)
    except OSError as e:
        return False, "cannot load DLL: %s" % e
    finally:
        key.Close()


def build_report(attempts, dll_path="", override="", result="", lang="vi"):
    L = []
    L.append("RemoteTabs RDP diagnostics")
    L.append("Python  : %s %s" % (platform.python_version(), platform.architecture()[0]))
    L.append("Windows : %s" % platform.platform())
    L.append("Result  : %s" % (result or "FAILED"))
    L.append("Override: %s   DLL path: %s" % (override or "-", dll_path or "-"))
    L.append("")
    L.append("mstscax.dll:")
    paths = ([dll_path] if dll_path else []) + default_dll_paths()
    for p in paths:
        if os.path.isfile(p):
            L.append("  found     %s (%d bytes)" % (p, os.path.getsize(p)))
        else:
            L.append("  missing   %s" % p)
    L.append("")
    L.append("Registry (HKCR\\CLSID\\...\\InprocServer32):")
    any_reg = False
    for name, clsid in RDP_CLASSES:
        r = registry_servers(clsid)
        if r["64-bit view"] or r["32-bit view"]:
            any_reg = True
        L.append("  %-14s 64:%s  32:%s" % (name, r["64-bit view"] or "not registered",
                                          r["32-bit view"] or "not registered"))
    L.append("")
    L.append("Attempts:")
    L += attempts or ["  (none)"]
    if not result:
        L.append("")
        L += ["* " + h for h in HINTS.get(lang, HINTS["en"])]
        if not any_reg:
            L.append("=> No RDP class is registered on this machine/view.")
    return "\n".join(L)


def create_control(QAxWidget, override="", dll_path="", lang="vi"):
    """Trả về (QAxWidget | None, báo cáo văn bản)."""
    override = normalize_spec(override)
    specs = []
    if override:
        specs.append(("override", override))
    specs += RDP_CLASSES
    specs += [(p, p) for p in PROGIDS]
    attempts = []

    def try_all(tag=""):
        for label, spec in specs:
            try:
                ax = QAxWidget(spec)
                ok = not ax.isNull()
            except Exception as e:          # noqa: BLE001
                attempts.append("  FAIL %s%-16s %s (%s)" % (tag, label, spec, e))
                continue
            if ok:
                attempts.append("  OK   %s%-16s %s" % (tag, label, spec))
                return ax, "%s %s" % (label, spec)
            attempts.append("  FAIL %s%-16s %s" % (tag, label, spec))
            ax.setParent(None)
        return None, ""

    ax, res = try_all()
    if ax is None and dll_path:
        ok, msg = register_per_user(dll_path)
        attempts.append("  per-user registration of %s: %s (%s)" %
                        (dll_path, "OK" if ok else "FAIL", msg))
        if ok:
            ax, res = try_all("[after register] ")
    return ax, build_report(attempts, dll_path, override, res if ax else "", lang)
