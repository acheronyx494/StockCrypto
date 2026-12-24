"""Reusable interactive and non-interactive terminal menu widgets."""

from __future__ import annotations

import math
import sys
from typing import Any, Callable, Iterable, Optional

from stockcrypto._lazy import lazy_attribute

cell_len = lazy_attribute("rich.cells", "cell_len")

from stockcrypto.config import ANSI_RESET
from stockcrypto.utils import clamp, strip_ansi
from stockcrypto.terminal import _menu_styles, read_key, term_width


class MenuItem:
    __slots__ = ("name", "description", "value", "section", "badge", "custom")

    def __init__(
        self,
        name: str,
        description: str = "",
        value: Any = None,
        section: str = "",
        badge: str = "",
        custom: bool = False,
    ) -> None:
        self.name = name
        self.description = description
        self.value = value
        self.section = section
        self.badge = badge
        self.custom = custom


class Menu:
    """Ollama-styled selector: ▸ cursor bar, grey descriptions, type-to-filter,
    pinned sections, scrolling window and an inline-expanding 'More...' item."""

    WINDOW = 10

    def __init__(
        self,
        title: str,
        items: list[MenuItem],
        *,
        filterable: bool = False,
        filter_hint: str = "Type to filter...",
        help_text: str = "↑/↓ navigate • enter select • esc quit",
        expanded_items: Optional[list[MenuItem]] = None,
        custom_item_factory: Optional[Callable[[str], Optional[MenuItem]]] = None,
        hotkeys: Optional[dict[str, str]] = None,
        inline: bool = True,
        keys: Optional[Iterable[str]] = None,
        out: Optional[Any] = None,
        key_reader: Optional[Callable[[], str]] = None,
    ) -> None:
        self.title = title
        self.inline = inline
        self._drawn_lines = 0
        self.hotkeys = dict(hotkeys) if hotkeys else {}
        self.last_value: Any = None
        self.base_items = list(items)
        self.expanded_items = list(expanded_items) if expanded_items else None
        self.filterable = filterable
        self.filter_hint = filter_hint
        self.help_text = help_text
        self.custom_item_factory = custom_item_factory
        self.keys = iter(keys) if keys is not None else None
        self.out = out
        self.key_reader = key_reader or read_key
        self.filter = ""
        self.cursor = 0
        self.expanded = False
        self._more_index = next(
            (i for i, it in enumerate(self.base_items) if it.value == "__more__"), None
        )

    # -- item selection helpers ------------------------------------------------
    def _all_items(self) -> list[MenuItem]:
        if self.expanded and self.expanded_items:
            return self.expanded_items
        return self.base_items

    def _filtered_items(self) -> list[MenuItem]:
        items = self._all_items()
        if not self.filterable or not self.filter:
            return items
        q = self.filter.lower()
        matches = [
            it for it in items
            if q in it.name.lower() or q in it.badge.lower() or q in it.description.lower()
        ]
        if self.custom_item_factory:
            exact = any(f"({self.filter.upper()})" in it.name.upper() for it in matches)
            if not exact:
                custom = self.custom_item_factory(self.filter)
                if custom is not None:
                    matches = matches + [custom]
        return matches

    def _window(self, items: list[MenuItem]) -> tuple[int, int, int]:
        n = len(items)
        if n == 0:
            return 0, 0, 0
        start = max(0, min(self.cursor - self.WINDOW + 1, n - self.WINDOW))
        start = min(start, self.cursor)
        start = max(0, start)
        end = min(n, start + self.WINDOW)
        return start, end, n - end

    # -- rendering -------------------------------------------------------------
    def render(self) -> str:
        st = _menu_styles()
        lines: list[str] = []
        if self.filterable:
            shown = self.filter if self.filter else f"{st['hint']}{self.filter_hint}{ANSI_RESET}"
            lines.append(f"{st['title']}{self.title}{ANSI_RESET} {shown}")
        else:
            lines.append(f"{st['title']}{self.title}{ANSI_RESET}")
        lines.append("")

        items = self._filtered_items()
        if self.filter and items:
            lines.append(f"  {st['section']}Top Results{ANSI_RESET}")
        elif self.filter and not items:
            lines.append(f"      {st['desc']}(no matches){ANSI_RESET}")

        start, end, remaining = self._window(items)
        bar_width = 0
        for it in items[start:end]:
            w = 6 + len(it.name) + (len(it.badge) + 3 if it.badge else 0)
            bar_width = max(bar_width, w)
        bar_width = max(40, min(bar_width + 2, term_width() - 1))
        last_section = None
        for idx in range(start, end):
            it = items[idx]
            if not self.filter and it.section and it.section != last_section:
                if last_section is not None:
                    lines.append("")
                lines.append(f"  {st['section']}{it.section}{ANSI_RESET}")
                last_section = it.section
            badge_txt = f" ({it.badge})" if it.badge else ""
            if idx == self.cursor:
                content = f"  ▸ {it.name}{badge_txt}"
                pad = " " * max(0, bar_width - len(content))
                lines.append(f"{st['selected']}{content}{pad}{ANSI_RESET}")
            else:
                badge = f" {st['badge']}({it.badge}){ANSI_RESET}" if it.badge else ""
                lines.append(f"    {it.name}{badge}")
            if it.description:
                lines.append(f"      {st['desc']}{it.description}{ANSI_RESET}")

        if remaining > 0:
            lines.append(f"      {st['more']}... and {remaining} more{ANSI_RESET}")

        lines.append("")
        lines.append(f"{st['help']}{self.help_text}{ANSI_RESET}")
        return "\n".join(lines)

    def _visual_lines(self, text: str) -> int:
        width = max(20, term_width() - 1)
        total = 0
        for ln in text.split("\n"):
            total += max(1, math.ceil(cell_len(strip_ansi(ln)) / width))
        return total

    def _clear_inline(self, out: Any) -> None:
        if self._drawn_lines <= 0:
            return
        if self._drawn_lines > 1:
            out.write(f"\x1b[{self._drawn_lines - 1}A")
        out.write("\r\x1b[J")
        self._drawn_lines = 0

    def _draw(self, out: Any) -> None:
        if self.inline:
            self._clear_inline(out)
            text = self.render()
            out.write(text)
            out.flush()
            self._drawn_lines = self._visual_lines(text)
            return
        out.write("\x1b[2J\x1b[H" + self.render())
        out.flush()

    # -- movement --------------------------------------------------------------
    def _move(self, delta: int) -> None:
        items = self._filtered_items()
        if not items:
            return
        if self.filter:
            self.cursor = int(clamp(self.cursor + delta, 0, len(items) - 1))
            return
        if delta > 0:
            if (
                self.expanded_items
                and not self.expanded
                and self._more_index is not None
                and self.cursor == self._more_index - 1
            ):
                self.expanded = True
                self.cursor = self._more_index
                return
            self.cursor = min(len(items) - 1, self.cursor + delta)
        else:
            if (
                self.expanded
                and self._more_index is not None
                and self.cursor == self._more_index
            ):
                self.expanded = False
                self.cursor = self._more_index - 1
                return
            self.cursor = max(0, self.cursor + delta)

    def _select_current(self) -> tuple[bool, Any]:
        items = self._filtered_items()
        if not (0 <= self.cursor < len(items)):
            return False, None
        it = items[self.cursor]
        if it.value == "__more__" and self.expanded_items:
            self.expanded = True
            self.cursor = self._more_index or 0
            return False, None
        return True, it.value

    # -- main loop -------------------------------------------------------------
    def run(self) -> Any:
        if self.keys is None and not sys.stdin.isatty():
            return self._run_numbered()
        out = self.out or sys.stdout
        interactive = self.keys is None
        if interactive:
            if self.inline:
                out.write("\x1b[?25l")
            else:
                out.write("\x1b[?1049h\x1b[?25l")
            out.flush()
        try:
            while True:
                self._draw(out)
                key = next(self.keys, "ctrl_c") if self.keys is not None else self.key_reader()
                if key in ("ctrl_c", "esc"):
                    return None
                if key == "up" or (key == "k" and not self.filterable):
                    self._move(-1)
                elif key == "down" or (key == "j" and not self.filterable):
                    self._move(1)
                elif key == "enter":
                    ok, value = self._select_current()
                    if ok:
                        self.last_value = value
                        return value
                elif key == "left":
                    if self.filterable and self.filter:
                        self.filter = ""
                        self.cursor = 0
                    elif self.filterable:
                        return None
                elif key == "backspace":
                    if self.filterable and self.filter:
                        self.filter = self.filter[:-1]
                        self.cursor = 0
                elif key == "space":
                    if self.filterable:
                        self.filter += " "
                        self.cursor = 0
                elif not self.filterable and len(key) == 1 and key.lower() in self.hotkeys:
                    items_now = self._filtered_items()
                    self.last_value = (
                        items_now[self.cursor].value if 0 <= self.cursor < len(items_now) else None
                    )
                    return self.hotkeys[key.lower()]
                elif len(key) == 1 and key.isprintable():
                    if self.filterable:
                        self.filter += key
                        self.cursor = 0
        finally:
            if interactive:
                if self.inline:
                    self._clear_inline(out)
                    out.write("\x1b[?25h")
                else:
                    out.write("\x1b[?25h\x1b[?1049l")
                out.flush()

    # -- numbered fallback for non-TTY stdin ------------------------------------
    def _run_numbered(self) -> Any:
        items = [it for it in self.base_items if it.value != "__more__"]
        if self.expanded_items:
            seen = {id(it) for it in items}
            for it in self.expanded_items:
                if it.value != "__more__" and id(it) not in seen:
                    items.append(it)
        stream = self.out or sys.stdout

        def show(rows: list[MenuItem], header: str = "") -> None:
            if header:
                stream.write(header + "\n")
            for i, it in enumerate(rows, 1):
                desc = f" — {it.description}" if it.description else ""
                badge = f" ({it.badge})" if it.badge else ""
                stream.write(f"  {i:>2}. {it.name}{badge}{desc}\n")
            stream.flush()

        stream.write(f"\n{self.title}\n")
        show(items)
        while True:
            prompt = "Enter number"
            if self.filterable:
                prompt += " (or type a name/symbol)"
            prompt += " [q = cancel]: "
            try:
                stream.write(prompt)
                stream.flush()
                raw = sys.stdin.readline()
            except KeyboardInterrupt:
                return None
            if raw == "":
                return None
            text = raw.strip()
            if text.lower() in ("q", "quit", "exit"):
                return None
            if text == "":
                if not self.filterable:
                    return None
                continue
            if text.isdigit():
                idx = int(text) - 1
                if 0 <= idx < len(items):
                    self.last_value = items[idx].value
                    return items[idx].value
                stream.write("  Not a valid number, try again.\n")
                continue
            if self.filterable:
                q = text.lower()
                primary = [
                    it for it in items
                    if q in it.name.lower() or q in it.badge.lower()
                ]
                matches = primary or [it for it in items if q in it.description.lower()]
                if len(matches) == 1:
                    self.last_value = matches[0].value
                    return matches[0].value
                if len(matches) > 1:
                    items = matches
                    show(items, f"\n  Matches for '{text}':")
                    continue
                if self.custom_item_factory:
                    custom = self.custom_item_factory(text)
                    if custom is not None:
                        self.last_value = custom.value
                        return custom.value
            stream.write("  No match — try a number, or a name/ticker.\n")
