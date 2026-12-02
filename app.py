#!/usr/bin/env python3
"""Interactive terminal for a per-user Mihomo proxy, Codex CLI, and Antigravity CLI."""
import curses
import http.client
import locale
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import Service

from screen import COMMAND_MAP, Row, field, home, picker, styles, working

def site_tests(svc):
    urls = [("OpenAI", "https://api.openai.com/v1/models"),
            ("Antigravity", "https://antigravity.google/"),
            ("GitHub", "https://api.github.com/"),
            ("arXiv", "https://arxiv.org/abs/2106.09685"),
            ("Hugging Face", "https://huggingface.co/api/models/google-bert/bert-base-uncased")]
    def check(pair):
        name, url = pair
        r = subprocess.run(["curl", "-qsSL", "--max-time", "18", "--connect-timeout", "7",
                            "-o", "/dev/null", "-w", "%{http_code}  %{time_total}s", url],
                           capture_output=True, text=True, env=svc.proxy_env())
        if r.returncode:
            return Row(name, f"curl {r.returncode}", tone="warn")
        code, elapsed = r.stdout.split()
        reachable = code.startswith("2") or (name == "OpenAI" and code == "401")
        return Row(f"{name}   {code}", elapsed, tone="good" if reachable else "warn")
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        return list(pool.map(check, urls))


class App:
    def __init__(self, svc):
        self.svc = svc
        self.delays = {}
        self.notice = "" if svc.config.exists() else "首次使用请先导入订阅，所需代理核心会自动安装"
        self.command = "codex" if svc.config.exists() else "import"
        self.problem = False
        self.agy_mode = 0

    def run(self, win):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        if hasattr(curses, "set_escdelay"):
            curses.set_escdelay(35)
        win.keypad(True)
        ink = styles()
        while True:
            online, node = self.svc.running(), ""
            if online:
                try:
                    node = self.svc.group()["now"]
                except (OSError, ValueError, RuntimeError, KeyError, http.client.HTTPException):
                    node = "未找到节点选择组"
            command = home(win, ink, online, self.svc.port, node, self.command, self.notice, self.problem)
            if command is None or command == "quit":
                return None
            self.command, self.notice, self.problem = command, "", False
            try:
                if command == "core":
                    self.notice = working(win, ink, "安装 Mihomo", self.svc.install_core)
                elif command == "import":
                    self.import_profile(win, ink)
                elif command == "stop":
                    if picker(win, ink, "停止代理", [Row("返回"), Row("停止代理")],
                              note="使用这个代理的程序将断开连接。") == 1:
                        self.notice = self.svc.stop()
                elif command == "agy":
                    mode = picker(
                        win, ink, "启动 Antigravity",
                        [Row("标准模式", "默认权限确认"), Row("跳过权限确认", "--dangerously-skip-permissions")],
                        initial=self.agy_mode,
                        note="跳过权限确认将自动批准所有工具执行请求。",
                    )
                    if mode is None:
                        continue
                    self.agy_mode = mode
                    if not online:
                        working(win, ink, "启动代理", self.svc.start)
                    return "启动 Antigravity" if mode == 0 else "启动 Antigravity（跳过权限确认）"
                else:
                    if not online:
                        working(win, ink, "启动代理", self.svc.start)
                    if command in ("codex", "login", "install", "install-agy"):
                        return COMMAND_MAP[command].label
                    if command == "start":
                        self.notice = "代理已就绪"
                    elif command == "refresh":
                        self.notice = working(win, ink, "更新订阅", self.svc.refresh)
                        self.delays.clear()
                    elif command == "check":
                        results = working(win, ink, "测试网站连接", site_tests, self.svc)
                        picker(win, ink, "网站连接结果", results,
                               note="HTTP 状态与耗时 · OpenAI 未登录时返回 401", report=True)
                    elif command == "latency":
                        self.delays = working(win, ink, "测试节点延时", self.svc.latency)
                        self.notice = f"已测得 {sum(bool(x) for x in self.delays.values())} 个节点的延时"
                        self.nodes(win, ink)
                    elif command == "nodes":
                        self.nodes(win, ink)
            except (OSError, ValueError, RuntimeError, KeyError, http.client.HTTPException, subprocess.SubprocessError) as err:
                self.notice, self.problem = str(err), True

    def nodes(self, win, ink):
        group = self.svc.group()
        names = group["all"]
        if not names:
            raise ValueError("没有可选节点，请检查订阅")
        rows = []
        for name in names:
            delay = self.delays.get(name)
            detail = f"{delay} ms" if delay else ("无结果" if self.delays else "")
            rows.append(Row(name, detail, current=name == group["now"]))
        current = names.index(group["now"]) if group["now"] in names else 0
        selected = picker(win, ink, "选择节点", rows, initial=current, search=True, note="● 当前出口")
        if selected is not None:
            self.notice = self.svc.select(names[selected])

    def import_profile(self, win, ink):
        mode = picker(win, ink, "导入订阅", [Row("HTTPS 订阅链接", "自动更新"), Row("本地订阅文件", "文件")])
        if mode is None:
            return
        if self.svc.config.exists():
            if picker(win, ink, "替换运行配置", [Row("返回"), Row("备份并替换")],
                      note="原配置将保存为 config.before-tui.yaml") != 1:
                return
        label = "粘贴 HTTPS 订阅链接" if mode == 0 else "输入订阅文件路径"
        value = field(win, ink, label, secret=(mode == 0))
        if value:
            self.notice = working(win, ink, "导入订阅", self.svc.import_subscription,
                                  value if mode == 0 else "", value if mode == 1 else None)
            self.delays.clear()


def run_installer(url, shell, env):
    # Both fetching and running the official installer use the selected proxy.
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "install.sh"
        r = subprocess.run(["curl", "-qfsSL", "--proto", "=https", "--proto-redir", "=https",
                            "--max-time", "60", "-o", str(target), url], env=env)
        if r.returncode:
            return f"官方安装器下载失败（curl {r.returncode}）"
        result = subprocess.run([shell, str(target)], env=env)
    return "操作已结束" if result.returncode == 0 else f"命令退出码 {result.returncode}"


def external(action, svc):
    env = svc.proxy_env()
    if action == "安装或更新 Codex":
        return run_installer("https://chatgpt.com/codex/install.sh", "sh", env)
    if action == "安装或更新 Antigravity":
        return run_installer("https://antigravity.google/cli/install.sh", "bash", env)
    if action in ("启动 Antigravity", "启动 Antigravity（跳过权限确认）"):
        exe = shutil.which("agy", path=env["PATH"])
        if not exe:
            return "请先选择「安装或更新 Antigravity」"
        args = [exe] if action == "启动 Antigravity" else [exe, "--dangerously-skip-permissions"]
        result = subprocess.run(args, env=env)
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
        sys.exit("请在交互式终端中运行 harness-dock")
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
