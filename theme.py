# -*- coding: utf-8 -*-
"""Bảng màu sáng / tối và stylesheet dùng chung cho app.py và sftp_tab.py."""
import sys

DARK = dict(
    name="dark", bar="#141518", tab="#26282d", tab_sel="#3d4048", text="#eceef2", muted="#9ea3ad", tab_text="#b4b9c4", accent="#4c9aff",
    tab_hover="#33363d", input="#202226", border="#44474f", btn="#3f4249", btn_hover="#4a4e57", block="#2a2c31",
    menu="#2b2d33", menu_sel="#454953", tool_hover="#34363c", tabclose_hover="#4a4e57", ov="255,255,255", sep="#3f4249",
    term_bg="#1e1e1e", term_fg="#d4d4d4", term_sel="#264f78",
    ansi=dict(black="#1e1e1e", red="#cd3131", green="#0dbc79", brown="#e5e510", blue="#2472c8", magenta="#bc3fbc",
              cyan="#11a8cd", white="#e5e5e5", brightblack="#7f7f7f", brightred="#f14c4c", brightgreen="#23d18b",
              brightbrown="#f5f543", brightblue="#3b8eea", brightmagenta="#d670d6", brightcyan="#29b8db",
              brightwhite="#ffffff"),
)
LIGHT = dict(
    name="light", bar="#d3d7de", tab="#bfc5ce", tab_sel="#ffffff", text="#14181d", muted="#4a515b", tab_text="#2c333c", accent="#0b66d6",
    tab_hover="#ccd1d9", input="#ffffff", border="#b8bdc6", btn="#dcdfe5", btn_hover="#cfd3da", block="#ffffff",
    menu="#ffffff", menu_sel="#dbe7f7", tool_hover="#d3d7de", tabclose_hover="#c3c8d0", ov="0,0,0", sep="#cfd3da",
    term_bg="#fbfbfb", term_fg="#2b2b2b", term_sel="#add6ff",
    ansi=dict(black="#2b2b2b", red="#c4262e", green="#107c10", brown="#8a6d00", blue="#0451a5", magenta="#a21ca2",
              cyan="#06788f", white="#6b6b6b", brightblack="#767676", brightred="#e03a3a", brightgreen="#16a34a",
              brightbrown="#a07a00", brightblue="#1e6fd9", brightmagenta="#c026c0", brightcyan="#0891b2",
              brightwhite="#2b2b2b"),
)
MODES = ("dark", "light", "system")


def system_is_light():
    """Windows: AppsUseLightTheme trong registry (1 = sáng). Ngoài Windows: coi là tối."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except Exception:
        return False


def resolve(mode):
    if mode == "light":
        return LIGHT
    if mode == "system":
        return LIGHT if system_is_light() else DARK
    return DARK


def _rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def _mix(a, b, k):
    """Trộn màu a với b theo tỉ lệ k (0..1)."""
    x, y = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(round(x[i] + (y[i] - x[i]) * k) for i in range(3))


def valid_hex(h):
    h = (h or "").strip()
    return len(h) == 7 and h[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in h[1:])


def with_tabbar(p, color):
    """Bảng màu có thêm các màu riêng cho thanh tab (tb_*). color rỗng/không hợp lệ -> trùng màu mặc định của giao diện."""
    q = dict(p)
    if not valid_hex(color):
        q.update(tb=p["bar"], tb_tab=p["tab"], tb_sel=p["tab_sel"], tb_text=p["text"], tb_tab_text=p["tab_text"],
                 tb_hover=p["tab_hover"], tb_ov=p["ov"], tb_ink=p["text"])
        return q
    c = color.lower()
    r, g, b = _rgb(c)
    dark = (0.299 * r + 0.587 * g + 0.114 * b) < 140
    if dark:
        q.update(tb=c, tb_tab=_mix(c, "#ffffff", 0.10), tb_sel=_mix(c, "#ffffff", 0.26), tb_hover=_mix(c, "#ffffff", 0.17),
                 tb_text="#ffffff", tb_tab_text=_mix(c, "#ffffff", 0.78), tb_ov="255,255,255", tb_ink="#e6ebf5")
    else:
        q.update(tb=c, tb_tab=_mix(c, "#000000", 0.08), tb_sel=_mix(c, "#ffffff", 0.85), tb_hover=_mix(c, "#000000", 0.14),
                 tb_text="#14181d", tb_tab_text=_mix(c, "#000000", 0.75), tb_ov="0,0,0", tb_ink="#2b2f36")
    return q


def tab_palette(p, base):
    """Màu (nền, nền khi chọn, nền khi rê chuột, chữ thường, chữ khi chọn) của một tab; base = màu riêng theo loại kết nối hoặc rỗng."""
    if not valid_hex(base):
        return dict(bg=p["tb_tab"], sel=p["tb_sel"], hover=p["tb_hover"], text=p["tb_tab_text"], sel_text=p["tb_text"])
    c = base.lower()

    def ink(bg):
        r, g, b = _rgb(bg)
        return "#ffffff" if (0.299 * r + 0.587 * g + 0.114 * b) < 140 else "#14181d"
    bg = _mix(p["tb"], c, 0.45)
    hv = _mix(p["tb"], c, 0.72)
    return dict(bg=bg, sel=c, hover=hv, text=ink(bg), sel_text=ink(c))


def app_style(p):
    p = p if "tb" in p else with_tabbar(p, "")
    return f"""
QWidget#root {{ background:{p['bar']}; }}
QWidget#bar {{ background:{p['tb']}; }}
QTabBar {{ background:{p['tb']}; qproperty-drawBase:0; }}
QTabBar::tab {{
    background:{p['tb_tab']}; color:{p['tb_tab_text']}; padding:0 10px; height:30px;
    margin:4px 4px 0 0; border-radius:10px;
}}
QTabBar::tab:selected {{ background:{p['tb_sel']}; color:{p['tb_text']}; }}
QTabBar::tab:hover:!selected {{ background:{p['tb_hover']}; color:{p['tb_text']}; }}
QToolButton#tabclose {{ font-size:10px; border-radius:9px; color:{p['tb_tab_text']}; }}
QToolButton#tabclose:hover {{ background:rgba({p['tb_ov']},40); color:{p['tb_text']}; }}
QWidget#bar QToolButton {{ color:{p['tb_ink']}; }}
QWidget#bar QToolButton:hover {{ background:rgba({p['tb_ov']},30); }}
QToolButton {{ border:none; color:{p['text']}; background:transparent;
              font-family:"Segoe UI Symbol","Segoe UI"; font-size:14px; }}
QToolButton:hover {{ background:{p['tool_hover']}; }}
QWidget#bar QToolButton#close:hover {{ background:#e81123; color:white; }}
QToolButton#plus {{ border-radius:15px; background:rgba({p['tb_ov']},26); }}
QToolButton#plus:hover {{ background:rgba({p['tb_ov']},48); }}
QWidget#bar QToolButton#max[hot="true"] {{ background:rgba({p['tb_ov']},30); }}
QDialog, QWidget#newpage, QMessageBox {{ background:{p['tab_sel']}; color:{p['text']}; }}
QLabel {{ color:{p['text']}; }}
QLineEdit, QComboBox {{ background:{p['input']}; color:{p['text']};
    border:1px solid {p['border']}; border-radius:4px; padding:4px 6px; }}
QComboBox QAbstractItemView {{ background:{p['menu']}; color:{p['text']}; selection-background-color:{p['menu_sel']};
    selection-color:{p['text']}; border:1px solid {p['border']}; }}
QPushButton {{ background:{p['btn']}; color:{p['text']}; border:none;
    border-radius:4px; padding:6px 14px; }}
QPushButton:hover {{ background:{p['btn_hover']}; }}
QPushButton#primary {{ background:{p['accent']}; color:white; }}
QFrame#block {{ background:{p['block']}; border-radius:10px; }}
QTreeWidget {{ background:transparent; color:{p['text']}; border:none;
    font-size:14px; outline:0; }}
QTreeWidget::item {{ padding:6px 4px; border-radius:6px; margin:1px 0; }}
QTreeWidget::item:hover {{ background:rgba({p['ov']},22); }}
QTreeWidget::item:selected {{ background:rgba({p['ov']},34); color:{p['text']}; }}
QToolButton#gear {{ font-size:18px; border-radius:7px; padding:2px 8px; color:{p['muted']}; }}
QToolButton#gear:hover {{ background:rgba({p['ov']},20); color:{p['text']}; }}
QToolButton#xbtn {{ font-size:12px; font-weight:600; border-radius:7px; padding:5px 10px; color:{p['muted']}; }}
QToolButton#xbtn:hover {{ background:rgba({p['ov']},20); color:{p['text']}; }}
QToolButton#xbtn[state="ours"] {{ color:#23d18b; background:rgba(35,209,139,30); }}
QToolButton#xbtn[state="external"] {{ color:{p['accent']}; }}
QToolButton#xbtn[state="busy"] {{ color:#e5e510; }}
QPlainTextEdit {{ background:{p['input']}; color:{p['text']}; border:1px solid {p['border']}; border-radius:4px;
    font-family:Consolas,"Cascadia Mono","DejaVu Sans Mono",monospace; font-size:12px; }}
QToolButton#flag {{ border:2px solid transparent; border-radius:7px; padding:3px; }}
QToolButton#flag:hover {{ background:rgba({p['ov']},20); }}
QToolButton#flag:checked {{ border-color:{p['accent']}; background:rgba(76,154,255,45); }}
QMenu {{ background:{p['menu']}; color:{p['text']}; border:1px solid {p['border']}; }}
QMenu::item {{ padding:6px 22px; }}
QMenu::item:selected {{ background:{p['menu_sel']}; }}
QMenu::separator {{ height:1px; background:{p['sep']}; margin:4px 8px; }}
QCheckBox {{ color:{p['text']}; }}
QScrollBar:vertical {{ background:transparent; width:12px; margin:0; }}
QScrollBar::handle:vertical {{ background:rgba({p['ov']},60); border-radius:5px; min-height:24px; margin:2px; }}
QScrollBar::handle:vertical:hover {{ background:rgba({p['ov']},95); }}
QScrollBar:horizontal {{ background:transparent; height:12px; margin:0; }}
QScrollBar::handle:horizontal {{ background:rgba({p['ov']},60); border-radius:5px; min-width:24px; margin:2px; }}
QScrollBar::handle:horizontal:hover {{ background:rgba({p['ov']},95); }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QToolTip {{ background:{p['menu']}; color:{p['text']}; border:1px solid {p['border']}; }}
"""


def sftp_style(p):
    return f"""
QTreeWidget#files {{ background:transparent; color:{p['text']}; border:none; font-size:13px; outline:0; }}
QTreeWidget#files::item {{ padding:3px 4px; margin:0; border-radius:5px; }}
QTreeWidget#files::item:hover {{ background:rgba({p['ov']},22); }}
QTreeWidget#files::item:selected {{ background:rgba({p['ov']},40); color:{p['text']}; }}
QHeaderView {{ background:transparent; }}
QHeaderView::section {{ background:transparent; color:{p['muted']}; border:none; border-bottom:1px solid {p['sep']}; padding:4px 6px; }}
QLabel#sftpinfo {{ color:{p['muted']}; font-size:12px; }}
QProgressBar {{ background:{p['input']}; border:1px solid {p['border']}; border-radius:4px; text-align:center; color:{p['text']}; height:16px; }}
QProgressBar::chunk {{ background:{p['accent']}; border-radius:3px; }}
QSplitter::handle {{ background:transparent; }}
QFrame#pathbar {{ background:{p['input']}; border:1px solid {p['border']}; border-radius:4px; }}
QFrame#pathbar QLineEdit {{ border:none; background:transparent; }}
QToolButton#crumb {{ padding:2px 6px; border-radius:5px; color:{p['text']}; font-size:13px; }}
QToolButton#crumb:hover {{ background:rgba({p['ov']},34); }}
"""
