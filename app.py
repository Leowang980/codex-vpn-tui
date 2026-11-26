#!/usr/bin/env python3
"""Interactive terminal for a per-user Mihomo proxy and Codex CLI."""
import curses
import http.client
import unicodedata
import locale
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import Service

ACTIONS = [
    "启动 Codex", "选择节点", "测试节点延时", "测试网站连接",
    "导入订阅", "更新订阅", "启动代理", "停止代理",
    "安装 Mihomo", "安装或更新 Codex", "登录 Codex", "退出",
]


def line(win, y, text, style=0):
    h, w = win.getmaxyx()
    if 0 <= y < h - 1 and w > 3:
        try:
            remaining = w - 3
            for i, char in enumerate(text):
                remaining -= 0 if unicodedata.combining(char) else (2 if unicodedata.east_asian_width(char) in "WF" else 1)
                if remaining < 0:
                    text = text[:i]
                    break
            win.addstr(y, 1, text, style)
            win.clrtoeol()
        except curses.error:
            pass


def choose(win, title, items, note="", initial=0, searchable=False):
    cursor, query = initial, ""
    while True:
        h, _ = win.getmaxyx()
        rows = [i for i, text in enumerate(items) if query.casefold() in text.casefold()]
        cursor = max(0, min(cursor, len(rows) - 1))
        page = max(1, h - 7)
        top = max(0, min(cursor - page // 2, len(rows) - page))
        win.erase()
        line(win, 0, title, curses.A_BOLD)
        line(win, 1, note)
        if query:
            line(win, 2, "筛选：" + query)
        for row, ix in enumerate(rows[top:top + page], 3):
            active = rows[cursor] == ix
            line(win, row, ("› " if active else "  ") + items[ix], curses.A_REVERSE if active else 0)
        if not rows:
            line(win, 3, "没有匹配项")
        line(win, h - 2, "↑↓ 选择  Enter 确认  q 返回" + ("  / 搜索" if searchable else ""))
        win.refresh()
        key = win.get_wch()
        if key in ("q", "\x1b"):
            return None
        if key in ("\n", "\r", curses.KEY_ENTER) and rows:
            return rows[cursor]
        if key in (curses.KEY_UP, "k"):
            cursor -= 1
        elif key in (curses.KEY_DOWN, "j"):
            cursor += 1
        elif key == curses.KEY_NPAGE:
            cursor += page
        elif key == curses.KEY_PPAGE:
            cursor -= page
        elif key == "/" and searchable:
            query = field(win, "按名称筛选节点（留空显示全部）") or ""
            cursor = 0


def field(win, label, secret=False):
    chars = []
    while True:
        win.erase()
        h, w = win.getmaxyx()
        line(win, 0, label, curses.A_BOLD)
        text = ("•" * len(chars)) if secret else "".join(chars)
        line(win, 2, text[-max(1, w - 6):] + "▏")
        line(win, h - 2, "Enter 确认  Esc 取消")
        win.refresh()
        key = win.get_wch()
        if key == "\x1b":
            return None
        if key in ("\r", "\n", curses.KEY_ENTER):
            return "".join(chars).strip()
        if key in ("\b", "\x7f", curses.KEY_BACKSPACE):
            if chars:
                chars.pop()
        elif key == "\x15":
            chars.clear()
        elif isinstance(key, str) and key.isprintable():
            chars.append(key)


def busy(win, text):
    win.erase()
    line(win, 0, text, curses.A_BOLD)
    win.refresh()


def site_tests(svc):
    urls = [("OpenAI", "https://api.openai.com/v1/models"), ("GitHub", "https://api.github.com/"),
            ("arXiv", "https://arxiv.org/abs/2106.09685"),
            ("Hugging Face", "https://huggingface.co/api/models/google-bert/bert-base-uncased")]
    def check(pair):
        name, url = pair
        r = subprocess.run(["curl", "-qsSL", "--max-time", "18", "--connect-timeout", "7",
                            "-o", "/dev/null", "-w", "%{http_code}  %{time_total}s", url],
                           capture_output=True, text=True, env=svc.proxy_env())
        if r.returncode:
            return f"{name}   连接失败（curl {r.returncode}）"
        detail = "（服务可达，未带 API 密钥）" if name == "OpenAI" and r.stdout.startswith("401") else ""
        return f"{name}   HTTP {r.stdout}{detail}"
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        return list(pool.map(check, urls))


class App:
    def __init__(self, svc):
        self.svc = svc
        self.delays = {}
        self.notice = "" if svc.config.exists() else "首次使用请先导入订阅，所需代理核心会自动安装"
        self.cursor = 0 if svc.config.exists() else ACTIONS.index("导入订阅")

    def run(self, win):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        win.keypad(True)
        while True:
            online = self.svc.running()
            status = "代理已停止"
            if online:
                try:
                    status = "127.0.0.1:" + str(self.svc.port) + "  ·  " + self.svc.group()["now"]
                except (OSError, RuntimeError, KeyError):
                    status = "代理已启动，未找到「节点选择」组"
            i = choose(win, "Codex VPN   /   " + status, ACTIONS, self.notice, self.cursor)
            if i is None or ACTIONS[i] == "退出":
                return None
            self.cursor, self.notice = i, ""
            action = ACTIONS[i]
            try:
                if action == "安装 Mihomo":
                    busy(win, "检查或下载 Mihomo…")
                    self.notice = self.svc.install_core()
                elif action == "导入订阅":
                    self.import_profile(win)
                elif action == "停止代理":
                    if choose(win, "停止后，使用此代理的程序会断开连接。", ["返回", "停止代理"]) == 1:
                        self.notice = self.svc.stop()
                else:
                    busy(win, "正在连接本机代理…")
                    self.svc.start()
                    if action in ("启动 Codex", "登录 Codex", "安装或更新 Codex"):
                        return action
                    if action == "启动代理":
                        self.notice = "代理已就绪"
                    elif action == "更新订阅":
                        busy(win, "正在更新订阅…")
                        self.notice = self.svc.refresh()
                        self.delays.clear()
                    elif action == "测试网站连接":
                        busy(win, "正在通过当前节点访问四个网站…")
                        choose(win, "网站连接结果", site_tests(self.svc), "Enter 返回")
                    elif action == "测试节点延时":
                        busy(win, "正在批量测试节点，最多等待 120 秒…")
                        self.delays = self.svc.latency()
                        self.notice = f"收到 {sum(bool(x) for x in self.delays.values())} 个测速结果"
                        self.nodes(win)
                    elif action == "选择节点":
                        self.nodes(win)
            except (OSError, ValueError, RuntimeError, KeyError, http.client.HTTPException, subprocess.SubprocessError) as err:
                self.notice = str(err)

    def nodes(self, win):
        group = self.svc.group()
        names = group["all"]
        labels = []
        for name in names:
            delay = self.delays.get(name)
            timing = (f"   {delay} ms" if delay else "   超时或无结果") if self.delays else ""
            labels.append(("● " if name == group["now"] else "  ") + name + timing)
        if not names:
            raise ValueError("没有可选节点，请检查订阅")
        current = names.index(group["now"]) if group["now"] in names else 0
        selected = choose(win, "选择节点", labels, "● 当前出口", current, searchable=True)
        if selected is not None:
            self.notice = self.svc.select(names[selected])

    def import_profile(self, win):
        mode = choose(win, "导入 Clash / Mihomo 订阅", ["HTTPS 订阅链接", "本地订阅文件"])
        if mode is None:
            return
        if self.svc.config.exists():
            if choose(win, "替换运行配置？现有配置将备份到 config.before-tui.yaml。",
                      ["返回", "备份并替换"]) != 1:
                return
        value = field(win, "粘贴 HTTPS 订阅链接" if mode == 0 else "输入订阅文件路径", secret=(mode == 0))
        if not value:
            return
        busy(win, "正在校验订阅并启动代理…")
        self.notice = self.svc.import_subscription(value if mode == 0 else "", value if mode == 1 else None)
        self.delays.clear()


def external(action, svc):
    env = svc.proxy_env()
    if action == "安装或更新 Codex":
        # Both fetching and running the official installer use the selected proxy.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "install.sh"
            r = subprocess.run(["curl", "-qfsSL", "--proto", "=https", "--proto-redir", "=https",
                                "--max-time", "60", "-o", str(target),
                                "https://chatgpt.com/codex/install.sh"], env=env)
            if r.returncode:
                return f"官方安装器下载失败（curl {r.returncode}）"
            result = subprocess.run(["sh", str(target)], env=env)
    else:
        exe = shutil.which("codex", path=env["PATH"])
        if not exe:
            return "请先选择「安装或更新 Codex」"
        if action == "启动 Codex":
            args = [exe, "--no-daemon"]
        else:
            args = [exe, "login", "--device-auth"]
        result = subprocess.run(args, env=env)
    return "操作已结束" if result.returncode == 0 else f"命令退出码 {result.returncode}"


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("请在交互式终端中运行 codex-vpn-tui")
    locale.setlocale(locale.LC_ALL, "")
    svc = Service()
    app = App(svc)
    while True:
        action = curses.wrapper(app.run)
        if action is None:
            return
        try:
            app.notice = external(action, svc)
        except KeyboardInterrupt:
            app.notice = "已返回面板"
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            app.notice = str(e)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
