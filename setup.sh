#!/usr/bin/env bash
set -euo pipefail

MODEL="qwen3.5:9b"
if [[ "${1:-}" == "--lite" ]]; then
  MODEL="qwen2.5:3b"
fi

echo "==> Setting up Lyra (model: ${MODEL})"

if ! command -v ollama >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "==> Installing Ollama via Homebrew..."
    brew install ollama
  else
    echo "Error: Homebrew and Ollama were not found. Install Ollama from https://ollama.com/download" >&2
    exit 1
  fi
fi

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "==> Starting Ollama service..."
  if command -v brew >/dev/null 2>&1 && brew services list >/dev/null 2>&1; then
    brew services start ollama >/dev/null 2>&1 || true
  fi
  if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    nohup ollama serve >/tmp/lyra-ollama.log 2>&1 &
    sleep 2
  fi
fi

echo "==> Pulling ${MODEL}..."
ollama pull "${MODEL}"

echo "==> Installing Python dependencies with uv (Python 3.12)..."
uv sync --python 3.12

echo "==> Downloading offline neural voices (~205 MB)..."
uv run lyra --download-voices

echo "==> Downloading offline Whisper STT model (~460 MB)..."
uv run lyra --download-stt

if command -v swiftc >/dev/null 2>&1; then
  echo "==> Compiling native glowing screen overlay..."
  swiftc -swift-version 5 -O -framework AppKit -framework Foundation \
    native/lyra_overlay.swift -o .venv/bin/lyra-overlay

  echo "==> Compiling native Lyra desktop app..."
  swiftc -swift-version 5 -O -framework AppKit -framework WebKit -framework Foundation \
    native/lyra_desktop.swift -o .venv/bin/lyra-desktop
fi

echo "==> Installing global launchers at ~/.local/bin/lyra and ~/.local/bin/lyra-app..."
mkdir -p "${HOME}/.local/bin"
cat > "${HOME}/.local/bin/lyra" <<EOF
#!/usr/bin/env bash
exec "$(pwd)/.venv/bin/lyra" "\$@"
EOF
chmod +x "${HOME}/.local/bin/lyra"

cat > "${HOME}/.local/bin/lyra-app" <<EOF
#!/usr/bin/env bash
export LYRA_PYTHON="$(pwd)/.venv/bin/python"
exec "$(pwd)/.venv/bin/lyra-desktop" "\$@"
EOF
chmod +x "${HOME}/.local/bin/lyra-app"

echo ""
echo "Setup complete!"
echo "  Desktop app:        lyra-app"
echo "  Voice + Text CLI:   lyra"
echo "  Text-only CLI:      lyra --text"
