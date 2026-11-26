# Codex VPN TUI

在 AutoDL 或其他 Linux SSH 终端里，通过一个中文菜单管理 Mihomo 订阅和节点、验证网络、安装和启动 Codex。代理监听本机 `127.0.0.1:7890`。适用于没有 TUN 设备或 systemd 的容器。

![Codex VPN 终端首页，含代理状态、当前出口与命令栏](docs/terminal.png)

## 安装

需要 Python 3.8+（含标准库 curses）、Bash、curl 7.71+ 和 Git。首次下载代码需要能访问 GitHub。

```bash
git clone https://github.com/Leowang980/codex-vpn-tui.git
cd codex-vpn-tui
bash install.sh
~/.local/bin/codex-vpn-tui
```

如果 `~/.local/bin` 已在 PATH 中，直接输入 `codex-vpn-tui` 即可。更新时在克隆的目录中运行 `git pull --ff-only` 和 `bash install.sh`。

## 键盘操作

首页按方向键选择常用操作，或输入斜杠命令并按 Enter。例如，`/nodes` 打开节点列表，`/check` 测试网站连接。单独输入 `/` 会显示全部命令，输入中文动作名称也能筛选。节点列表按 `/` 就地搜索，Esc 清除筛选，再按一次返回。终端设置了 `NO_COLOR` 时使用单色显示。

## 第一次使用

1. **导入订阅**。粘贴 Clash/Mihomo 格式的 HTTPS 订阅链接，或选择本地订阅文件。链接输入时会隐藏。程序会复用已安装的 Mihomo，或者在 Linux x86_64 上从官方发行版下载并校验固定版本的核心。
2. **选择节点**。用方向键选中节点，按 Enter 切换。输入 `/` 可以按名称筛选。**测试节点延时** 会批量测量经各个节点访问测试地址的时间，并显示可选择的结果。
3. **测试网站连接**。面板经当前节点检查 OpenAI、GitHub、arXiv 和 Hugging Face，显示 HTTP 状态和耗时。OpenAI 的未登录接口返回 401 表示服务可达，账号登录和模型可用性需实际发起 Codex 请求确认。
4. **安装或更新 Codex → 登录 Codex**。安装器来自 OpenAI；设备码登录按屏幕提示在浏览器完成。已有支持 `--no-daemon` 的 Codex 可以直接使用。
5. **启动 Codex**。Codex 接管当前终端。退出 Codex 后回到菜单，按 `q` 退出面板。之后在项目目录中打开面板即可继续使用。

## 运行行为

| 项目 | 行为 |
| --- | --- |
| 代理范围 | 启动 Codex 和联网测试时设置子进程的 HTTP、HTTPS 代理。普通终端保持自己的网络设置。 |
| 后台服务 | 请求 Codex 使用 `--no-daemon`，避免复用走旧 SSH 转发的共享 Codex 后台服务。Mihomo 独立运行，面板退出后可继续使用。 |
| 订阅更新 | HTTPS 订阅每 24 小时自动更新，也可从菜单手动刷新。本地文件导入的是一份快照，可通过重新导入更新。 |
| 节点选择 | 每次测速由用户触发。手动选择组会保留所选出口，测速完成后可以决定是否切换。 |
| 已有配置 | 支持复用先前 AutoDL 安装的 `~/.config/mihomo/controller.sock` 和「节点选择」组。打开界面会读取状态，重新导入则需确认替换，旧配置保存在同目录的 `config.before-tui.yaml`。 |
| 私有文件 | 订阅地址、节点缓存、Mihomo 日志在自己的 `~/.config/mihomo/`。请不要把这个目录上传到 GitHub。Codex 登录由官方 CLI 管理。 |

如果新机器暂时无法访问 GitHub，可以从另一台机器下载本项目源码和对应架构的官方 Mihomo 二进制，上传后将可执行的 `mihomo` 放到 PATH，再运行安装命令。如果首次获取订阅也失败，可以在自己的电脑下载服务商给出的 Clash 格式文件，上传后使用「本地订阅文件」。

## 验证

```bash
python3 -m unittest -v
```

安装 Mihomo 后，集成测试会在临时目录和随机本机端口上启动独立实例，验证节点切换、重启恢复和无效订阅回滚。测试使用虚构节点。

项目使用 [Mihomo 官方核心 v1.19.34](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.34) 和 [OpenAI 官方 Codex CLI 安装器](https://developers.openai.com/codex/cli/)。
