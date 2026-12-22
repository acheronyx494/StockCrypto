"""Cross-platform terminal sizing, styles, and key input."""

from __future__ import annotations

import contextlib
import os
import shutil
import sys

from stockcrypto.config import (
    ANSI_BOLD, ANSI_ITALIC, ANSI_REVERSE, BADGE_STYLE, DESC_STYLE,
    HELP_STYLE, MORE_STYLE, SECTION_STYLE, SELECTED_STYLE, TITLE_STYLE,
)


def _menu_styles() -> dict[str, str]:
    """Styles for the menu engine, dropping all colour codes when NO_COLOR is set."""
    if os.environ.get("NO_COLOR"):
        return {
            "title": ANSI_BOLD,
            "desc": "",
            "help": "",
            "section": ANSI_BOLD,
            "selected": ANSI_BOLD + ANSI_REVERSE,
            "badge": "",
            "more": ANSI_ITALIC,
            "hint": ANSI_ITALIC,
        }
    return {
        "title": TITLE_STYLE,
        "desc": DESC_STYLE,
        "help": HELP_STYLE,
        "section": SECTION_STYLE,
        "selected": SELECTED_STYLE,
        "badge": BADGE_STYLE,
        "more": MORE_STYLE,
        "hint": ANSI_ITALIC,
    }


# ---------------------------------------------------------------------------
# Console / encoding helpers
# ---------------------------------------------------------------------------


def term_width(default: int = 88) -> int:
    try:
        cols = shutil.get_terminal_size((default, 24)).columns
    except Exception:
        cols = default
    return max(60, min(cols, 110))


def _decode_posix_key(seq: bytes) -> str:
    """Turn raw bytes from a POSIX terminal into a key name."""
    if not seq:
        return ""
    if seq.startswith(b"\x1b"):
        s = seq.decode("ascii", "ignore")
        if len(s) == 1:
            return "esc"
        if s.startswith("\x1b[") or s.startswith("\x1bO"):
            final = s[-1]
            mapped = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end"}
            if final in mapped:
                return mapped[final]
        if s in ("\x1b[1~", "\x1b[7~"):
            return "home"
        if s in ("\x1b[4~", "\x1b[8~"):
            return "end"
        if s == "\x1b[5~":
            return "pgup"
        if s == "\x1b[6~":
            return "pgdn"
        if s == "\x1b[3~":
            return "delete"
        return ""
    try:
        ch = seq.decode("utf-8")
    except UnicodeDecodeError:
        ch = seq.decode("latin-1", "ignore")
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x03":
        return "ctrl_c"
    if ch in ("\x7f", "\x08"):
        return "backspace"
    if ch == "\t":
        return "tab"
    if ch == " ":
        return "space"
    return ch


@contextlib.contextmanager
def _cbreak_stdin(raw: bool = False):
    """Put a POSIX terminal into cbreak/raw mode for the duration of the block."""
    if os.name == "nt":
        yield
        return
    try:
        import termios
        import tty
    except ImportError:
        yield
        return
    try:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
    except Exception:
        yield
        return
    try:
        if raw:
            tty.setraw(fd)
        else:
            tty.setcbreak(fd)
        yield
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        except Exception:
            pass


def _read_key_posix() -> str:
    import select

    fd = sys.stdin.fileno()
    try:
        first = os.read(fd, 1)
    except OSError:
        return "ctrl_c"
    if not first:
        return "ctrl_c"
    if first == b"\x1b":
        seq = first
        # Give the rest of an escape sequence (arrow keys etc.) a moment to arrive.
        for _ in range(6):
            ready, _, _ = select.select([fd], [], [], 0.03)
            if not ready:
                break
            try:
                chunk = os.read(fd, 1)
            except OSError:
                break
            if not chunk:
                break
            seq += chunk
            if len(seq) >= 3 and (seq.endswith(b"~") or seq[-1:].isalpha()):
                break
        return _decode_posix_key(seq)
    if first[0] >= 0xC0:  # multi-byte UTF-8 character
        need = 1 if first[0] < 0xE0 else (2 if first[0] < 0xF0 else 3)
        seq = first
        for _ in range(need):
            ready, _, _ = select.select([fd], [], [], 0.02)
            if not ready:
                break
            seq += os.read(fd, 1)
        return _decode_posix_key(seq)
    return _decode_posix_key(first)


def read_key() -> str:
    """Read one keypress (msvcrt on Windows, termios on macOS/Linux)."""
    if os.name != "nt":
        if not sys.stdin.isatty():
            try:
                line = sys.stdin.readline()
            except Exception:
                return "ctrl_c"
            if line == "":
                return "ctrl_c"
            line = line.rstrip("\r\n")
            return "enter" if line == "" else line
        with _cbreak_stdin(raw=True):
            return _read_key_posix()

    import msvcrt

    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        code = msvcrt.getwch()
        return {
            "H": "up", "P": "down", "K": "left", "M": "right",
            "G": "home", "O": "end", "I": "pgup", "Q": "pgdn",
        }.get(code, "")
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x1b":
        return "esc"
    if ch == "\x08":
        return "backspace"
    if ch == "\x03":
        return "ctrl_c"
    if ch == "\t":
        return "tab"
    if ch == " ":
        return "space"
    return ch
