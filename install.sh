#!/usr/bin/env bash
set -eu
src="$(cd "$(dirname "$0")" && pwd)"
app="$HOME/.local/share/harness-dock"
bin="$HOME/.local/bin"
python3 -c 'import curses,sys; sys.exit(sys.version_info < (3,8))' || { echo "需要 Python 3.8+ 和 curses" >&2; exit 1; }
command -v curl >/dev/null
mkdir -p "$app" "$bin"
install -m 0644 "$src/app.py" "$src/core.py" "$src/screen.py" "$app/"
cat > "$bin/harness-dock" <<'EOF'
#!/bin/sh
exec python3 "$HOME/.local/share/harness-dock/app.py" "$@"
EOF
chmod 755 "$bin/harness-dock"
ln -sfn harness-dock "$bin/codex-vpn-tui"
printf '运行 %s/harness-dock\n' "$bin"
