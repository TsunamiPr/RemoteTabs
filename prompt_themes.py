# -*- coding: utf-8 -*-
"""
Theme prompt đẹp cho bash, đẩy vào shell lúc kết nối - KHÔNG cần cài gì trên server.

Cách hoạt động (do SshTerminal điều khiển):
  1. dò:  gửi một dòng ngắn để hỏi $BASH_VERSION và xem có `base64` không (shell khác bash -> bỏ qua);
  2. nạp: gửi 1 dòng `eval "$(printf %s <base64> | base64 -d)"` chứa script thuần ASCII bên dưới;
  3. toàn bộ phần echo của hai bước trên bị ẩn khỏi màn hình, và hai dòng lệnh bị xoá khỏi history.
Script chỉ đặt PS1/PROMPT_COMMAND cho phiên hiện tại, không ghi file nào trên server.
"""
import base64

THEME_LABELS = {
    "powerline": ("Powerline (giống agnoster của Oh My Zsh)", "Powerline (agnoster-like, as in Oh My Zsh)"),
    "clean": ("Clean (2 dòng, ❯ đổi màu theo kết quả lệnh)", "Clean (2 lines, ❯ colour follows exit status)"),
    "cwd": ("Giữ prompt cũ, chỉ theo dõi thư mục hiện tại", "Keep the server's prompt, only track the current directory"),
}

# Toàn bộ script là ASCII: ký tự đặc biệt tạo bằng printf bát phân (tránh readline/locale làm hỏng).
_HEAD = r"""
if [ -n "$BASH_VERSION" ]; then
"""

_CWD_FN = r"""
__rt_cwd() {
  local p=${PWD//%/%25}
  p=${p// /%20}; p=${p//\#/%23}; p=${p//\?/%3F}
  printf '\033]7;file://%s%s\007' "${HOSTNAME}" "$p"
}
"""

_PRELUDE = r"""
shopt -s promptvars 2>/dev/null
__rt_sep=$(printf '\356\202\260'); __rt_br=$(printf '\356\202\240'); __rt_ell=$(printf '\342\200\246')
__rt_x=$(printf '\342\234\227'); __rt_arrow=$(printf '\342\235\257')
case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in *[Uu][Tt][Ff]*8*) __rt_u=1;; *) __rt_u=;; esac
__rt_who="${USER:-$(id -un 2>/dev/null)}@${HOSTNAME%%.*}"
ls --color=auto -d / >/dev/null 2>&1 && alias ls='ls --color=auto'
if [ -z "$LS_COLORS" ] && command -v dircolors >/dev/null 2>&1; then eval "$(dircolors -b)"; fi
alias grep='grep --color=auto' 2>/dev/null
__rt_info() {
  local a n
  if [ -n "$HOME" ]; then __rt_pp=${PWD/#$HOME/\~}; else __rt_pp=$PWD; fi
  IFS=/ read -ra a <<< "$__rt_pp"
  n=${#a[@]}
  if [ "$n" -gt 4 ]; then __rt_pp="${__rt_ell}/${a[n-3]}/${a[n-2]}/${a[n-1]}"; fi
  __rt_gb=; __rt_gd=
  if __rt_gb=$(git symbolic-ref --short -q HEAD 2>/dev/null || git rev-parse --short HEAD 2>/dev/null); then
    if git rev-parse -q --verify HEAD >/dev/null 2>&1; then git diff-index --quiet HEAD -- 2>/dev/null || __rt_gd=1; fi
  else
    __rt_gb=
  fi
}
"""

_POWERLINE = r"""
__rt_add() {
  local E=$'\033' S=$'\001' T=$'\002'
  if [ -n "$__rt_prev" ]; then
    if [ -n "$__rt_u" ]; then __rt_buf+="${S}${E}[38;5;${__rt_prev};48;5;${1}m${T}${__rt_sep}"
    else __rt_buf+="${S}${E}[38;5;${__rt_prev};48;5;${1}m${__rt_sep}${T}"; fi
  fi
  __rt_buf+="${S}${E}[38;5;${2};48;5;${1}m${T} ${3} "
  __rt_prev=$1
}
__rt_ps1() {
  local rc=$? E=$'\033' S=$'\001' T=$'\002'
  __rt_buf=; __rt_prev=
  if [ "$rc" -ne 0 ]; then __rt_add 160 231 "${__rt_x} ${rc}"; fi
  if [ "$EUID" -eq 0 ]; then __rt_add 124 231 "$__rt_who"; else __rt_add 238 252 "$__rt_who"; fi
  __rt_info
  __rt_add 31 231 "$__rt_pp"
  if [ -n "$__rt_gb" ]; then
    if [ -n "$__rt_gd" ]; then __rt_add 214 16 "${__rt_br} ${__rt_gb} +"; else __rt_add 148 16 "${__rt_br} ${__rt_gb}"; fi
  fi
  if [ -n "$__rt_u" ]; then __rt_buf+="${S}${E}[0;38;5;${__rt_prev}m${T}${__rt_sep}${S}${E}[0m${T} "
  else __rt_buf+="${S}${E}[0;38;5;${__rt_prev}m${__rt_sep}${E}[0m${T} "; fi
  __rt_p=$__rt_buf
  __rt_cwd
}
"""

_CLEAN = r"""
__rt_ps1() {
  local rc=$? E=$'\033' S=$'\001' T=$'\002' uc=114 c=76
  [ "$EUID" -eq 0 ] && uc=196
  [ "$rc" -ne 0 ] && c=196
  __rt_info
  __rt_p="${S}${E}[1;38;5;${uc}m${T}${__rt_who}${S}${E}[0m${T} ${S}${E}[1;38;5;75m${T}${__rt_pp}${S}${E}[0m${T}"
  if [ -n "$__rt_gb" ]; then
    __rt_p+=" ${S}${E}[38;5;214m${T}(${__rt_gb}${__rt_gd:+ +})${S}${E}[0m${T}"
  fi
  __rt_p+=$'\n'"${S}${E}[1;38;5;${c}m${T}${__rt_arrow}${S}${E}[0m${T} "
  __rt_cwd
}
"""

_CWD_ONLY = r"""
__rt_ps1() { local rc=$?; __rt_cwd; return $rc; }
"""

_PS1 = r"""
PS1='${__rt_p}'
"""

_FOOT = r"""
case ";${PROMPT_COMMAND};" in *";__rt_ps1;"*) ;; *) PROMPT_COMMAND="__rt_ps1${PROMPT_COMMAND:+;${PROMPT_COMMAND}}";; esac
__rt_h() { local n x; read -r n x <<< "$(history 1)"; case "$x" in *RTINJ*|*RTPROBE*) history -d "$n" 2>/dev/null;; esac; }
__rt_h; __rt_h; unset -f __rt_h
printf '\033]777;rt-done\007'
fi
"""

THEMES = {"powerline": _HEAD + _PRELUDE + _CWD_FN + _POWERLINE + _PS1 + _FOOT,
          "clean": _HEAD + _PRELUDE + _CWD_FN + _CLEAN + _PS1 + _FOOT,
          "cwd": _HEAD + _CWD_FN + _CWD_ONLY + _FOOT}
for _t in THEMES.values():
    _t.encode("ascii")                       # đảm bảo thuần ASCII


def snippet(theme):
    return THEMES[theme]


def probe_line():
    """Dòng dò: in marker chứa $BASH_VERSION và cờ `b64` nếu có lệnh base64."""
    return (b" : RTPROBE; printf '\\033]777;rt;%s|%s\\007' \"${BASH_VERSION:-no}\" "
            b"\"$(command -v base64 >/dev/null 2>&1 && echo b64)\"\r")


def inject_line(theme):
    b64 = base64.b64encode(THEMES[theme].encode("ascii"))
    return b" : RTINJ; eval \"$(printf %s '" + b64 + b"' | base64 -d)\"\r"
