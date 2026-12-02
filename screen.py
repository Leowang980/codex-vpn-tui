"""Keyboard-driven, cell-aware views for the SSH terminal."""
import curses
import itertools
import os
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path


BRAND = "Harness Dock"


@dataclass(frozen=True)
class Command:
    name: str
    label: str


COMMANDS = (
    Command("codex", "启动 Codex"), Command("agy", "启动 Antigravity"),
    Command("nodes", "选择节点"), Command("latency", "测试节点延时"),
    Command("check", "测试网站连接"), Command("import", "导入订阅"),
    Command("refresh", "更新订阅"), Command("start", "启动代理"),
    Command("stop", "停止代理"), Command("core", "安装 Mihomo"),
    Command("install", "安装或更新 Codex"), Command("login", "登录 Codex"),
    Command("install-agy", "安装或更新 Antigravity"), Command("quit", "退出"),
)
COMMAND_MAP = {c.name: c for c in COMMANDS}
ENTER = ("\n", "\r", curses.KEY_ENTER)
BACKSPACE = ("\x7f", "\b", curses.KEY_BACKSPACE)


def cells(text):
    """Yield display clusters with widths. Keep wide names and flags intact."""
    cluster, size, regional = "", 0, False
    for ch in text:
        code = ord(ch)
        if code < 32 or 127 <= code <= 159:
            ch = " "
        mark = unicodedata.category(ch) in ("Mn", "Me") or 0x1F3FB <= code <= 0x1F3FF
        flag = 0x1F1E6 <= code <= 0x1F1FF
        if cluster and (mark or ch == "\u200d" or cluster.endswith("\u200d") or (flag and regional)):
            cluster += ch
            if ch == "\ufe0f" or flag or "\u200d" in cluster:
                size = max(size, 2)
            regional = False
        else:
            if cluster:
                yield cluster, size
            cluster = ch
            size = 0 if mark else (2 if unicodedata.east_asian_width(ch) in "WF" else 1)
            regional = flag
    if cluster:
        yield cluster, size


def width(text):
    return sum(n for _, n in cells(text))


def fit(text, limit, tail=False):
    parts = list(cells(text))
    if sum(n for _, n in parts) <= limit:
        return "".join(c for c, _ in parts)
    if limit < 1:
        return ""
    budget = limit - 1
    picked = []
    for cluster, n in reversed(parts) if tail else parts:
        if n > budget:
            break
        picked.append(cluster)
        budget -= n
    return "…" + "".join(reversed(picked)) if tail else "".join(picked) + "…"


def styles():
    ink = {"accent": curses.A_BOLD, "muted": curses.A_NORMAL, "good": curses.A_BOLD,
           "warn": curses.A_BOLD, "title": curses.A_BOLD, "plain": curses.A_NORMAL}
    if os.environ.get("NO_COLOR") or not curses.has_colors():
        return ink
    try:
        curses.start_color()
        curses.use_default_colors()
        colors = (173, 245, 72, 167) if curses.COLORS >= 256 else (
            curses.COLOR_YELLOW, -1, curses.COLOR_GREEN, curses.COLOR_RED)
        for i, (name, color) in enumerate(zip(("accent", "muted", "good", "warn"), colors), 1):
            curses.init_pair(i, color, -1)
            ink[name] = curses.color_pair(i)
        ink["accent"] |= curses.A_BOLD
    except curses.error:
        pass
    return ink


class Screen:
    def __init__(self, win, ink):
        self.win, self.ink = win, ink
        self.h, full = win.getmaxyx()
        self.bottom = self.h - (2 if self.h >= 18 else 1)
        margin = 3 if full >= 64 else 1
        self.w = max(0, min(92, full - 2 * margin))
        self.x = (full - self.w) // 2
        win.erase()

    def put(self, y, x, text, role="plain", span=None, tail=False):
        space = self.w - x
        if span is not None:
            space = min(span, space)
        if y < 0 or y >= self.h or x < 0 or space < 1:
            return
        try:
            self.win.addstr(y, self.x + x, fit(text, space, tail), self.ink[role])
        except curses.error:
            # SIGWINCH may resize the screen between measuring and writing.
            pass

    def rule(self, y):
        self.put(y, 0, "─" * self.w, "muted")

    def banner(self, online, port, node, directory):
        state = "● 代理在线" if online else "○ 代理离线"
        color = "good" if online else "muted"
        if self.h < 18:
            self.put(0, 0, "❯_ " + BRAND, "accent", max(0, self.w - width(state) - 1))
            self.put(0, max(0, self.w - width(state)), state, color)
            self.put(1, 0, node or directory, "muted")
            return 2
        if self.w < 56:
            self.put(1, 0, "❯_ " + BRAND, "accent", max(0, self.w - width(state) - 1))
            self.put(1, self.w - width(state), state, color)
            self.put(2, 0, directory, "muted", tail=True)
            self.put(3, 0, node or f"127.0.0.1:{port}", "plain")
            return 5
        top = 1
        self.put(top, 0, "╭" + "─" * (self.w - 2) + "╮", "accent")
        self.put(top + 5, 0, "╰" + "─" * (self.w - 2) + "╯", "accent")
        middle = self.w // 2
        for i, mark in enumerate(("▀█▄", "  ▀█▄", "  ▄█▀", "▄█▀   ▀▀▀")):
            y = top + 1 + i
            self.put(y, 0, "│", "accent")
            self.put(y, self.w - 1, "│", "accent")
            self.put(y, 4, mark, "accent")
        self.put(top + 2, 16, BRAND, "title")
        self.put(top + 3, 16, directory, "muted", middle - 18, tail=True)
        self.put(top + 1, middle + 2, state, color)
        self.put(top + 2, middle + 2, f"127.0.0.1:{port}", "muted")
        self.put(top + 3, middle + 2, node, span=self.w - middle - 5)
        return top + 7

    def heading(self, title):
        self.put(0, 0, "❯_", "accent")
        self.put(0, 4, BRAND, "title")
        self.put(0, 4 + width(BRAND) + 2, "/ " + title, "muted")
        self.rule(1)

    def prompt(self, y, value, hint):
        self.rule(y)
        self.put(y + 1, 0, "❯", "accent")
        self.put(y + 1, 3, value or hint, "plain" if value else "muted", tail=bool(value))
        self.rule(y + 2)

    def footer(self, text):
        self.put(self.bottom, 0, text, "muted")

    def refresh(self):
        self.win.refresh()


def navigate(key, cursor, count, page):
    if key in (curses.KEY_UP, "k"):
        cursor -= 1
    elif key in (curses.KEY_DOWN, "j"):
        cursor += 1
    elif key == curses.KEY_NPAGE:
        cursor += page
    elif key == curses.KEY_PPAGE:
        cursor -= page
    elif key == curses.KEY_HOME:
        cursor = 0
    elif key == curses.KEY_END:
        cursor = count - 1
    return max(0, min(cursor, count - 1))


def visible(count, cursor, capacity):
    top = max(0, min(cursor - capacity // 2, count - capacity))
    return range(top, min(count, top + capacity))


def home(win, ink, online, port, node, selected, notice, problem=False):
    directory = str(Path.cwd())
    base = str(Path.home())
    if directory == base or directory.startswith(base + "/"):
        directory = "~" + directory[len(base):]
    query = None
    common = ["codex", "agy", "nodes", "check", "import", ""]
    choices = common if selected in common else list(COMMAND_MAP)
    if choices is not common:
        query = ""
    cursor = choices.index(selected) if selected in choices else 0
    while True:
        s = Screen(win, ink)
        y = s.banner(online, port, node, directory)
        if notice and s.h >= 12:
            s.put(y, 0, ("! " if problem else "· ") + notice, "warn" if problem else "muted")
            y += 1
        s.prompt(y, "/" + query + "▏" if query is not None else "", "输入 / 查找命令")
        choices = common if query is None else [
            c.name for c in COMMANDS if query.casefold() in (c.name + " " + c.label).casefold()]
        cursor = max(0, min(cursor, len(choices) - 1))
        y += 4 if s.h >= 22 else 3
        s.put(y, 0, "常用操作" if query is None else f"命令 · {len(choices)}", "muted")
        y += 1
        page = max(1, s.bottom - y)
        col = 16 if s.w >= 48 else 12
        for j, i in enumerate(visible(len(choices), cursor, page)):
            name = choices[i]
            active = i == cursor
            s.put(y + j, 0, "›" if active else "", "accent")
            s.put(y + j, 3, "/" + name, "accent" if active else "plain", col - 4)
            s.put(y + j, col, COMMAND_MAP[name].label if name else "全部命令", "title" if active else "muted")
        if not choices:
            s.put(y, 3, "没有匹配的命令", "muted")
        if s.w < 46:
            s.footer("↑↓  Enter 执行  Esc 返回" if query is not None else "↑↓  Enter 执行  / 命令")
        else:
            s.footer("↑↓ 选择   Enter 执行   Esc 收起" if query is not None else "↑↓ 选择   Enter 执行   / 命令   q 退出")
        s.refresh()
        key = win.get_wch()
        if key in ENTER and choices:
            if choices[cursor]:
                return choices[cursor]
            query, cursor = "", 0
        elif key == "\x1b":
            if query is None:
                return None
            query, cursor = None, 0
        elif key == "q" and query is None:
            return None
        elif key == "/" and query is None:
            query, cursor = "", 0
        elif key in BACKSPACE and query is not None:
            query, cursor = (query[:-1] if query else None), 0
        elif key == "\x15" and query is not None:
            query, cursor = "", 0
        elif key == "\t" and query is not None and choices:
            query, cursor = choices[cursor], 0
        elif query is not None and isinstance(key, str) and key.isprintable():
            query += key
            cursor = 0
        else:
            cursor = navigate(key, cursor, len(choices), page)


@dataclass(frozen=True)
class Row:
    label: str
    detail: str = ""
    current: bool = False
    tone: str = "muted"


def picker(win, ink, title, rows, *, note="", initial=0, search=False, report=False):
    query, cursor = None, initial
    while True:
        s = Screen(win, ink)
        s.heading(title)
        y = 2
        if note:
            s.put(y, 0, note, "muted")
            y += 1
        if search:
            s.prompt(y, (query + "▏") if query is not None else "", "按 / 筛选节点")
            y += 3
        matches = [i for i, row in enumerate(rows) if (query or "").casefold() in row.label.casefold()]
        cursor = max(0, min(cursor, len(matches) - 1))
        page = max(1, s.bottom - y - int(search))
        if search:
            s.put(y, 0, f"节点  {cursor + 1 if matches else 0}/{len(matches)}", "muted")
            y += 1
        for offset, index in enumerate(visible(len(matches), cursor, page)):
            row = rows[matches[index]]
            active = index == cursor
            detail = fit(row.detail, s.w // 3)
            avail = s.w - width(detail) - 1 if detail else s.w
            s.put(y + offset, 0, ("●" if report else "›" if active else ""), row.tone if report else "accent")
            start = 2
            if search:
                if row.current:
                    s.put(y + offset, 2, "●", "good")
                start = 4
            s.put(y + offset, start, row.label, "accent" if active and not report else "plain", avail - start)
            s.put(y + offset, s.w - width(detail), detail, row.tone)
        if not matches:
            s.put(y, 1, "没有匹配项", "muted")
        if report:
            s.footer("Enter / Esc 返回")
        elif s.w < 46:
            s.footer("↑↓  Enter 确认  Esc 返回")
        else:
            s.footer("↑↓ 选择   Enter 确认   Esc 清除筛选" if query is not None else "↑↓ 选择   Enter 确认   Esc 返回")
        s.refresh()
        key = win.get_wch()
        if key in ENTER and matches:
            return matches[cursor]
        if key == "\x1b" and query is not None:
            query, cursor = None, initial
        elif key == "\x1b" or (key == "q" and query is None):
            return None
        elif key == "/" and search and query is None:
            query, cursor = "", 0
        elif key in BACKSPACE and query is not None:
            query, cursor = query[:-1], 0
        elif key == "\x15" and query is not None:
            query, cursor = "", 0
        elif query is not None and isinstance(key, str) and key.isprintable():
            query += key
            cursor = 0
        else:
            cursor = navigate(key, cursor, len(matches), page)


def field(win, ink, label, secret=False):
    chars = []
    while True:
        s = Screen(win, ink)
        s.heading("导入订阅")
        s.put(3, 0, label, "title")
        value = "•" * len(chars) if secret else "".join(chars)
        s.prompt(5 if s.h >= 12 else 4, value + "▏", "")
        s.footer("Enter 提交   Ctrl+U 清空   Esc 返回")
        s.refresh()
        key = win.get_wch()
        if key == "\x1b":
            return None
        if key in ENTER:
            return "".join(chars).strip()
        if key in BACKSPACE:
            if chars:
                chars.pop()
        elif key == "\x15":
            chars.clear()
        elif isinstance(key, str) and key.isprintable():
            chars.append(key)


def working(win, ink, label, fn, *args):
    started = time.monotonic()
    frames = itertools.cycle("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(fn, *args)
        while not task.done():
            s = Screen(win, ink)
            s.heading(label)
            s.put(3, 0, next(frames), "accent")
            s.put(3, 3, f"正在{label}…  {time.monotonic() - started:.0f}s")
            s.refresh()
            wait([task], timeout=.14)
        return task.result()
