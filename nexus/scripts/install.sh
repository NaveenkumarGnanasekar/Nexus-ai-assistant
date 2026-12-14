#!/usr/bin/env bash
# NEXUS installer for Ubuntu 22.04 / 24.04.  Usage: ./scripts/install.sh [--no-voice] [--no-models]
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
VOICE=1; MODELS=1
for a in "$@"; do case "$a" in --no-voice) VOICE=0;; --no-models) MODELS=0;; esac; done
say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

say "System packages"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip libgl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libdbus-1-3 \
  xdotool wmctrl xprintidle smartmontools ripgrep gnome-keyring libsecret-1-0 espeak-ng alsa-utils \
  $( [ $VOICE = 1 ] && echo libportaudio2 ) || true

say "Python virtual environment (.venv)"
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip wheel
if [ $VOICE = 1 ]; then pip install -r requirements.txt || { echo "Some optional packages failed - installing core set"; pip install PySide6 psutil requests cryptography numpy opencv-python pynput keyring; }
else pip install PySide6 psutil requests cryptography numpy opencv-python pynput keyring chromadb || pip install PySide6 psutil requests cryptography numpy opencv-python; fi
pip install -e . --no-deps

say "Ollama (local LLM engine)"
if ! command -v ollama >/dev/null; then
  echo "Ollama not found. Installing from https://ollama.com/install.sh (needs internet once)."
  curl -fsSL https://ollama.com/install.sh | sh || echo "!! Ollama install failed - install it manually from https://ollama.com"
fi
if [ $MODELS = 1 ] && command -v ollama >/dev/null; then
  (systemctl is-active --quiet ollama || (nohup ollama serve >/dev/null 2>&1 &)); sleep 3
  echo "Pulling a default chat model (qwen2.5:3b is light; use qwen2.5:7b / llama3.1:8b if you have 16 GB RAM):"
  ollama pull qwen2.5:3b || true
  ollama pull nomic-embed-text || true
fi

say "Face-recognition models (OpenCV YuNet + SFace, ~40 MB)"
python -m nexus.tools.fetch_models || echo "!! Could not download face models; run later: python -m nexus.tools.fetch_models"

if [ $VOICE = 1 ]; then
  say "Piper neural voice (optional; falls back to espeak-ng)"
  VD="$HOME/.local/share/nexus-assistant/voices"; mkdir -p "$VD"
  pip install piper-tts || true
  base=https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium
  [ -f "$VD/en_US-lessac-medium.onnx" ] || { curl -fL "$base/en_US-lessac-medium.onnx" -o "$VD/en_US-lessac-medium.onnx" && curl -fL "$base/en_US-lessac-medium.onnx.json" -o "$VD/en_US-lessac-medium.onnx.json"; } || echo "!! Piper voice download failed (espeak-ng will be used)"
  python - <<PY || true
from nexus.core.config import Config
c = Config()
import os
p = os.path.expanduser("~/.local/share/nexus-assistant/voices/en_US-lessac-medium.onnx")
if os.path.exists(p): c.set("voice.piper_model", p)
PY
  python -c "from faster_whisper import WhisperModel; WhisperModel('base.en', device='cpu', compute_type='int8')" || echo "!! Whisper model download failed; it will retry on first use"
fi

say "Launcher, autostart and Ctrl+Space shortcut"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
cat > "$HOME/.local/bin/nexus" <<LAUNCH
#!/usr/bin/env bash
exec "$ROOT/.venv/bin/python" -m nexus "\$@"
LAUNCH
chmod +x "$HOME/.local/bin/nexus"
cat > "$HOME/.local/share/applications/nexus.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=NEXUS
Comment=Local AI personal assistant
Exec=$ROOT/.venv/bin/python -m nexus
Icon=utilities-terminal
Terminal=false
Categories=Utility;
DESK
python - <<'PY'
from nexus.services import startup
startup.set_autostart(True)
print("autostart:", startup.autostart_file())
print(startup.install_gnome_shortcut()[1])
PY

say "Capability report"
python -m nexus.tools.selftest || true
say "Done!  Start NEXUS from the app menu or run:  ~/.local/bin/nexus"
echo "Press Ctrl+Space anywhere to summon the floating assistant (if the shortcut conflicts with your input method, change it in Settings > Keyboard > Shortcuts > NEXUS assistant)."
