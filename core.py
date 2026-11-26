"""Mihomo and Codex operations used by the terminal interface."""
import contextlib
import fcntl
import gzip
import hashlib
import http.client
import json
import os
import platform
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

GROUP, PROVIDER = "节点选择", "我的订阅"
TEST_URL = "https://www.gstatic.com/generate_204"
RELEASE = "https://github.com/MetaCubeX/mihomo/releases/download/v1.19.34/mihomo-linux-amd64-v1-v1.19.34.gz"
DIGEST = "0c07340a01408d033dda4088ea2a4c1e4d82aeed7b2f84f7c046e93b6ff3290c"


class LocalHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def api_at(sock, endpoint, method="GET", data=None, timeout=8):
    conn = LocalHTTP(sock, timeout)
    try:
        body = json.dumps(data).encode() if data is not None else None
        conn.request(method, endpoint, body, {"Content-Type": "application/json"})
        res = conn.getresponse()
        content = res.read()
        if res.status >= 400:
            raise RuntimeError(f"Mihomo 返回 HTTP {res.status}")
        return json.loads(content) if content.strip() else {}
    finally:
        conn.close()


def private_write(dest, data):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    os.replace(tmp, dest)


def download(url, dest, *, limit, agent=None):
    # curl reads the URL from stdin so subscription tokens stay out of argv.
    if (not url.startswith("https://") or not urlsplit(url).hostname or
            any(ord(c) < 33 or ord(c) == 127 or c in ('"', chr(92)) for c in url)):
        raise ValueError("请输入有效的 HTTPS 链接")
    args = ["curl", "-qfsSL", "--proto", "=https", "--proto-redir", "=https",
            "--connect-timeout", "10", "--max-time", "120", "--max-filesize", str(limit),
            "--retry", "1", "--retry-all-errors", "-o", str(dest), "-K", "-"]
    if agent:
        args += ["-A", agent]
    result = subprocess.run(args, input=f'url = "{url}"\n', text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"下载失败（curl {result.returncode}）。请检查网络，或使用本地订阅文件。")


class Service:
    def __init__(self, directory=None, port=7890):
        self.dir = directory or Path.home() / ".config/mihomo"
        self.config = self.dir / "config.yaml"
        self.sock = self.dir / "controller.sock"
        self.port = port
        self._child = None
        self.bin_dir = Path.home() / ".local/share/harness-dock/bin"

    def api(self, endpoint, *args, **kwargs):
        return api_at(self.sock, endpoint, *args, **kwargs)

    def running(self):
        try:
            return bool(self.api("/version", timeout=1).get("version"))
        except (OSError, ValueError, RuntimeError, http.client.HTTPException):
            return False

    def binary(self):
        legacy = Path.home() / ".local/share/codex-vpn-tui/bin/mihomo"
        for candidate in (self.bin_dir / "mihomo", legacy):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return shutil.which("mihomo")

    def install_core(self):
        binary = self.binary()
        if binary:
            return f"已检测到 {binary}"
        if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
            raise ValueError("内置下载支持 Linux x86_64。其他架构请先安装 mihomo。")
        self.bin_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=self.bin_dir) as tmp:
            archive, exe = Path(tmp) / "release.gz", Path(tmp) / "mihomo"
            download(RELEASE, archive, limit=64 * 1024**2)
            if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
                raise RuntimeError("Mihomo 安装包 SHA-256 校验失败")
            with gzip.open(archive, "rb") as src, exe.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            exe.chmod(0o755)
            subprocess.run([str(exe), "-v"], check=True, capture_output=True)
            exe.replace(self.bin_dir / "mihomo")
        return "Mihomo 已安装"

    @contextlib.contextmanager
    def locked(self):
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.dir / "start.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @staticmethod
    def daemon_env():
        return {k: v for k, v in os.environ.items()
                if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}

    def _start(self):
        if self.running():
            return
        if not self.binary() or not self.config.exists():
            raise RuntimeError("请先安装 Mihomo 并导入订阅")
        with socket.socket() as check:
            if check.connect_ex(("127.0.0.1", self.port)) == 0:
                raise RuntimeError(f"本机 {self.port} 端口已被占用")
        with (self.dir / "service.log").open("ab") as log:
            proc = subprocess.Popen([self.binary(), "-d", str(self.dir)], env=self.daemon_env(),
                                    start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    break
                if self.running():
                    self._child = proc
                    return
                time.sleep(.1)
            raise RuntimeError(f"启动失败，可在本机查看 {self.dir / 'service.log'}")
        except BaseException:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            raise

    def start(self):
        with self.locked():
            self._start()
        return "代理已启动"

    def import_subscription(self, url="", local=None):
        self.install_core()
        with self.locked():
            providers = self.dir / "providers"
            providers.mkdir(mode=0o700, exist_ok=True)
            # A unique cache lets a failed import roll back without touching active nodes.
            with tempfile.NamedTemporaryFile(dir=providers, prefix="tui-", suffix=".yaml", delete=False) as f:
                cache = Path(f.name)
            before = self.config.read_bytes() if self.config.exists() else None
            backup = self.dir / "config.before-tui.yaml"
            prior_backup = backup.read_bytes() if backup.is_file() else None
            was_running = self.running()
            changed = False
            try:
                if local:
                    source = Path(local).expanduser()
                    if not source.is_file() or source.stat().st_size > 16 * 1024**2:
                        raise ValueError("请选择不超过 16 MiB 的订阅文件")
                    shutil.copyfile(source, cache)
                else:
                    download(url, cache, agent="clash.meta/1.19.34", limit=16 * 1024**2)
                provider = {"type": "file" if not url else "http", "path": str(cache.relative_to(self.dir))}
                if url:
                    provider.update(url=url, interval=86400, header={"User-Agent": ["clash.meta/1.19.34"]})
                cfg = {"mixed-port": self.port, "allow-lan": False, "log-level": "warning", "mode": "rule",
                       "external-controller-unix": str(self.sock), "proxy-providers": {PROVIDER: provider},
                       "proxy-groups": [{"name": GROUP, "type": "select", "use": [PROVIDER],
                                         "exclude-filter": "剩余流量|距离下次重置|剩余.*重置|套餐到期"}],
                       "rules": ["MATCH," + GROUP]}
                payload = json.dumps(cfg, ensure_ascii=False, indent=2).encode()
                if before:
                    private_write(backup, before)
                private_write(self.config, payload)
                changed = True
                if was_running:
                    self.reload()
                else:
                    self._start()
                nodes = self.api("/providers/proxies/" + quote(PROVIDER))["proxies"]
                if not nodes or not any(n["name"] in self.group()["all"] for n in nodes):
                    raise ValueError("订阅没有可选择的节点")
            except BaseException:
                if changed:
                    if before is None:
                        self.config.unlink(missing_ok=True)
                    else:
                        private_write(self.config, before)
                    if was_running and before:
                        self.reload()
                    elif self.running():
                        self._stop_owned()
                if changed and before:
                    if prior_backup is None:
                        backup.unlink(missing_ok=True)
                    else:
                        private_write(backup, prior_backup)
                cache.unlink(missing_ok=True)
                raise
            # Prune only the cache referenced by the backup that was replaced.
            def previous_cache(config):
                try:
                    rel = json.loads(config or b"{}")["proxy-providers"][PROVIDER]["path"]
                    path = self.dir / rel
                    if path.parent == providers and path.match("tui-*.yaml"):
                        return path
                except (KeyError, ValueError, TypeError):
                    pass
                return None
            stale = previous_cache(prior_backup)
            if stale and stale not in (previous_cache(before), cache):
                stale.unlink(missing_ok=True)
        return f"已导入 {len(nodes)} 个条目，请在「选择节点」中选择出口"

    def _stop_owned(self):
        # Only stop a core launched by this configuration and owning the private controller.
        import signal
        import struct
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(self.sock))
            pid, uid, _ = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        if uid != os.getuid() or os.fsencode(self.dir) not in args or Path(os.fsdecode(args[0])).name != "mihomo":
            raise RuntimeError("无法确认这个代理进程的身份")
        os.kill(pid, signal.SIGTERM)
        if self._child and self._child.pid == pid:
            self._child.wait(timeout=5)
            self._child = None
        for _ in range(50):
            if not self.running():
                return
            time.sleep(.1)
        raise RuntimeError("代理进程仍在运行")

    def stop(self):
        with self.locked():
            if self.running():
                self._stop_owned()
        return "代理已停止"

    def reload(self):
        self.api("/configs?force=true", "PUT", {"path": str(self.config)}, timeout=45)

    def group(self):
        return self.api("/proxies/" + quote(GROUP, safe=""))

    def select(self, name):
        self.api("/proxies/" + quote(GROUP, safe=""), "PUT", {"name": name})
        if self.group()["now"] != name:
            raise RuntimeError("节点选择未生效")
        return "当前节点：" + name

    def latency(self):
        query = urlencode({"url": TEST_URL, "timeout": 5000})
        return self.api("/group/" + quote(GROUP) + "/delay?" + query, timeout=120)

    def refresh(self):
        p = "/providers/proxies/" + quote(PROVIDER)
        if self.api(p).get("vehicleType") == "File":
            raise ValueError("这是本地订阅，请使用「导入订阅」选择更新后的文件")
        self.api(p, "PUT", timeout=120)
        return f"订阅已更新，共 {len(self.api(p)['proxies'])} 个条目"

    def proxy_env(self):
        env = os.environ.copy()
        for key in ("http_proxy", "https_proxy", "all_proxy"):
            env[key] = env[key.upper()] = f"http://127.0.0.1:{self.port}"
        env["no_proxy"] = env["NO_PROXY"] = "localhost,127.0.0.1,::1"
        env["PATH"] = str(Path.home() / ".local/bin") + os.pathsep + env.get("PATH", "")
        return env
