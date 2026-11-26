#!/usr/bin/env bash
set -eu
src="$(cd "$(dirname "$0")" && pwd)"
app="$HOME/.local/share/codex-vpn-tui"
bin="$HOME/.local/bin"
python3 -c 'import curses,sys; sys.exit(sys.version_info < (3,8))' || { echo "需要 Python 3.8+ 和 curses" >&2; exit 1; }
command -v curl >/dev/null
mkdir -p "$app" "$bin"
install -m 0644 "$src/app.py" "$src/core.py" "$src/screen.py" "$app/"
cat > "$bin/codex-vpn-tui" <<'EOF'
#!/bin/sh
exec python3 "$HOME/.local/share/codex-vpn-tui/app.py" "$@"
EOF
chmod 755 "$bin/codex-vpn-tui"
printf '运行 %s/codex-vpn-tui\n' "$bin"
