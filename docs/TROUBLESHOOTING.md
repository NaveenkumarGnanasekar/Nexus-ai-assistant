# Troubleshooting

Run `python -m nexus.tools.selftest` first: it lists what works on your machine and how to fix what does not.
Logs: `~/.local/share/nexus-assistant/nexus.log` (secrets are redacted). Debug mode: `nexus --debug`.

| Symptom | Cause / fix |
|---|---|
| Pill says "Groq: add API key in Settings" | Settings → AI model → paste key → *Save key* → *Test connection*. Keys come from console.groq.com → API Keys. |
| "Groq rejected the API key" (401/403) | Key revoked/mistyped: re-enter it. Check no spaces/newline. |
| "Groq rate limit reached" (429) | Free tier limits: wait the shown seconds, pick a smaller model (`llama-3.1-8b-instant`), or lower *Max reply length*. |
| "Cannot reach Groq" | No internet/proxy/firewall to api.groq.com. NEXUS keeps working for rule commands and (if installed) falls back to Ollama. |
| Model not listed | *Detect available models*; models change over time — type any current Groq model id into the box. |
| Key storage says "protected file" | No system keyring found; install `gnome-keyring` + `pip install keyring secretstorage` for stronger storage. |
| "Groq: add API key in Settings" | Settings → AI model → paste key → Save key. Keys start with `gsk_`. |
| "Groq rejected the API key" / rate-limit message | Re-create the key at console.groq.com; for 429 wait the stated seconds or choose a lighter model (`llama-3.1-8b-instant`). |
| "Cannot reach Groq" | Offline or blocked network. NEXUS falls back to Ollama if installed (`--with-ollama`), otherwise rule commands still work. |
| "Ollama offline" pill, chat says it can't reach Ollama | `systemctl status ollama` or run `ollama serve`. Host is configurable in Settings → AI model. Rule-based commands work without it. |
| "No chat model installed" | `ollama pull qwen2.5:3b` (light) or `qwen2.5:7b` / `llama3.1:8b`; then *Settings → AI model → Detect*. |
| Replies are slow / RAM high | Use a smaller model, lower *Context window* (2048), set *Keep model loaded* to `2m`, or *Unload model now*. |
| Ctrl+Space does nothing | Wayland: run `python -m nexus.tools.selftest` and check GNOME shortcut in *Settings → Keyboard → Custom shortcuts* ("NEXUS assistant"). Input methods (IBus/Fcitx) often own Ctrl+Space — rebind to e.g. Super+N. X11: `pip install pynput`. |
| Window does not open from the menu | NEXUS may already be running in the tray; click the tray icon or run `nexus --show`. On GNOME install the *AppIndicator* extension to see tray icons. |
| `qt.qpa.plugin: Could not load the Qt platform plugin "xcb"` | `sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0` |
| Voice: "Missing Python package" / no mic | `pip install faster-whisper sounddevice` and `sudo apt install libportaudio2`. Check the input device in *Settings → Sound*. Raise/lower *Voice-activity threshold* if it never/always triggers. |
| No spoken replies | Install a TTS engine: `sudo apt install espeak-ng`, or Piper (`pip install piper-tts` + voice `.onnx`, set path in Settings → Voice). Check *Mute* (robot ring button). |
| Wake word never fires | Enable *Wake word listening*, use the tiny model, speak after a pause. It listens only when speech is detected. Echo from speakers can interfere — use headphones. |
| Face unlock unavailable | Run `python -m nexus.tools.fetch_models` (needs internet once); `pip install opencv-python` (≥4.8); a keyring is required: `sudo apt install gnome-keyring libsecret-1-0 && pip install keyring secretstorage`. Camera permission/index: *Settings → Vault & privacy → Camera index*. |
| Face check keeps failing | Good front light; follow the head-turn prompts slowly (preview is mirrored); re-enroll; lower threshold slightly (0.30–0.36). PIN always works. |
| "Too many failed attempts" | Vault back-off (15 s doubling). Wait, then retry. |
| CPU temperature shows n/a | Sensor not exposed: `sudo apt install lm-sensors && sudo sensors-detect`. VMs usually expose none. |
| GPU card shows n/a | NVIDIA: install driver so `nvidia-smi` works. AMD: `amdgpu` driver. Intel: frequency only. |
| Drive health unsupported | `sudo apt install smartmontools` and allow `smartctl` (root) – NEXUS never escalates privileges by itself. |
| App usage / idle stats empty | X11 + `sudo apt install xdotool xprintidle`. Wayland cannot expose active windows. |
| Too many/few notifications | Settings → Monitoring: thresholds, *Max notifications per hour*, reminder intervals; use Focus mode. |
| Knowledge base finds nothing | Add folders in *Memory → Knowledge base*, press *Re-index*. Only text/code extensions listed in config `workspace.extensions` are indexed. |
| Chroma errors | NEXUS falls back to its built-in SQLite vector store automatically; delete `~/.local/share/nexus-assistant/vectors` to rebuild. |
| Config broken | Delete `~/.config/nexus-assistant/config.json` (a `.corrupt.json` copy is kept automatically). |
| Restore from backup | Unzip `~/NEXUS/backups/nexus-backup-*.zip`; copy `data/*` to `~/.local/share/nexus-assistant/` (vault stays encrypted with your PIN) and `config/config.json` to `~/.config/nexus-assistant/`. |
| Uninstall | `./scripts/uninstall.sh` (data folders are left for you to delete). |
