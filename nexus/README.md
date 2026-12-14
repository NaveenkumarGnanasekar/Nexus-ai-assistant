# NEXUS — Neural EXecutive Utility System

A private, **100 % local** AI personal assistant for Ubuntu: an animated differential-drive robot companion, an Ollama-powered
brain with long-term memory and local RAG, a project/task manager, an encrypted vault with face authentication, laptop-health
monitoring, reminders, voice interaction and desktop automation — one integrated PySide6 application.

![dashboard](docs/screenshots/dashboard-bright.png)

| | |
|---|---|
| ![robot moods](docs/screenshots/robot-moods.png) | ![dark](docs/screenshots/dashboard-dark.png) |

> **What was verified.** The whole code base is covered by 21 automated tests (services, safety rules, vault encryption, RAG,
> notification flood control, a mock-Ollama end-to-end run, and offscreen GUI tests that open every page/dialog) and was rendered
> and inspected as screenshots. Hardware-dependent paths — microphone/Whisper/Piper, the camera face flow, NVIDIA/AMD telemetry, a real
> Ollama server, the tray icon and X11 hot-keys — could not be exercised in the build sandbox. They are written defensively,
> report their status in the UI (and in `python -m nexus.tools.selftest`) and degrade gracefully. See *Known limitations*.

---------------------------------------------------------------------

## 1. Install (Ubuntu 22.04 / 24.04)

```bash
unzip nexus.zip && cd nexus
./scripts/install.sh            # add --no-voice or --no-models to skip big downloads
~/.local/bin/nexus              # or launch "NEXUS" from the app menu
```

The installer: installs apt dependencies, creates `.venv`, installs Python packages, installs **Ollama** and pulls
`qwen2.5:3b` + `nomic-embed-text`, downloads the OpenCV face models, installs the **Piper** voice and Whisper model,
creates the launcher, registers **autostart** (`~/.config/autostart/nexus.desktop`) and the **Ctrl+Space** GNOME shortcut,
then prints a capability report.

Manual install: `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && pip install -e . --no-deps`
and `python -m nexus.tools.fetch_models`.

Everything runs offline after installation (models are downloaded once). Data locations:

| What | Where |
|---|---|
| SQLite memory, vectors, logs, audit log, vault | `~/.local/share/nexus-assistant/` |
| Settings | `~/.config/nexus-assistant/config.json` (defaults: `config/nexus.default.json`) |
| Notes, backups | `~/NEXUS/notes`, `~/NEXUS/backups` |

## 2. First 5 minutes

1. Start NEXUS. The robot appears in the middle of the dashboard; click it (or press **Alt+2**) to open the conversation.
2. Create a project (**Projects → New**) or just say *“create project AMR navigation”*.
3. Try the commands below. Open **Settings → Workspace/Memory → Knowledge base** and add your ROS 2 workspace so NEXUS can answer from your code and docs.
4. **Vault → Create vault**, then **Security → Enroll face** for face unlock (PIN always remains the fallback).
5. Press **Ctrl+Space** anywhere for the floating assistant. Close the window: NEXUS keeps running in the tray.

### Things you can say (no LLM inference needed — instant & free)
- *Create a task to complete my AMR navigation implementation by Sunday*
- *Show all my pending robotics tasks* · *Which project requires my attention today?* · *What was I working on yesterday?*
- *Remind me to stretch in 30 minutes* · *Start focus mode 50 minutes* · *I drank water*
- *Remember that the lidar frame is base_scan* · *Take a note: …* · *Search docs for costmap inflation*
- *How is my laptop?* · *Morning briefing* · *Daily report* · *Weekly report* · *App usage*
- *Open terminal* · *Open firefox* · *Find file nav2_params* · *Run command: ros2 topic list* · *Show the structure of ~/ros2_ws*
- *Switch model to llama3* · *Back up now* · *help*

Anything else (debugging a traceback, explaining code, design questions…) goes to your local model with relevant memories and
document snippets injected. The model may also *act* (create tasks, reminders, notes, run approved commands) via a strict,
whitelisted action protocol.

## 3. Feature map (spec → implementation)

| Spec | Where |
|---|---|
| 2 Ollama AI, model switching, streaming, long-term memory, RAG, offline | `services/ai.py`, `assistant.py`, `memory.py`, `rag.py`, `vectorstore.py` |
| 3 Animated robot, moods, notification animations | `ui/robot.py`, `ui/shell.py` (toasts) |
| 4 Ctrl+Space, floating UI, tray, autostart, wake word, STT/TTS, barge-in | `services/hotkey.py`, `startup.py`, `voice.py`, `ui/shell.py` |
| 5 Project manager, NL commands, reports | `services/projects.py`, `intents.py`, `reports.py`, `ui/pages/projects.py` |
| 6 Encrypted vault, face auth + liveness, auto-lock, LLM separation | `services/vault.py`, `face_auth.py`, `ui/pages/vault.py` |
| 7 Health monitoring, thresholds, advice | `services/monitor.py` |
| 8 Productivity: water/break/stretch, focus, screen time | `services/productivity.py` |
| 9 Robotics/programming assistant | system prompt, `rag.py` (tree/ROS 2 package detection, grep, RAG), debug-session memory |
| 10 Desktop automation with confirmations | `services/automation.py` |
| 11 SQLite + vector memory, inspect/edit/delete | `core/db.py`, `ui/pages/memory.py` |
| 12 Briefing, calendar (+.ics), semantic search, clipboard assistant, backups, app usage, reports | `reports.py`, `calendar.py`, `backup.py`, dashboard |
| 13/17 Bright/dark futuristic dashboard, interactive cards, gauges, charts | `ui/theme.py`, `widgets.py`, `ui/pages/*` |
| 15 Performance & reliability | see §7 |

## 4. Using the interface

- **Dashboard** — click the *CPU / GPU / Temperatures / Memory / Storage* cards for live detail windows (history charts, per-core bars,
  24 h stored temperature history, drive health); click a *project* to open its tasks; click a *deadline* to edit the task;
  click a *reminder* for Postpone/Dismiss; ✓ / clock buttons reset or snooze water/break/stretch timers; click **Vault** to authenticate.
- **Robot** — eyes follow the mouse, it reacts when you approach, and the ring buttons around it are: 🎤 voice · 💬 conversation ·
  🔒 vault · 🎯 focus mode · 🔊 mute voice · ⚙ settings. Clicking the robot opens the conversation. It sleeps after inactivity.
- **Notifications** — animated toasts with a mini-robot; *Got it* (acknowledge), *Later* (5/10/30/60 min) and *Dismiss*.
  Water/break/stretch timers react to your choice. Excess notifications are muted automatically (hourly budget, per-key cool-downs,
  focus mode). Critical alerts always get through and stay until you act.
- Shortcuts: **Ctrl+Space** floating assistant · **Alt+1…9** pages · **Esc** stop generating/speaking.

## 5. Security & privacy model

* **Vault**: AES-256-GCM per entry, random data key wrapped with a scrypt-derived key (PIN/password ≥ 6 chars). Stored in its own
  SQLite file (`vault.db`, mode 0600). Wrong-PIN attempts are throttled (back-off after 5). Auto-lock (default 120 s) wipes the key from memory.
* **Face unlock** (optional): OpenCV YuNet + SFace, fully local. A random **head-turn challenge** (left/right, random order) plus
  motion check provides active liveness. The face template and a second wrapped copy of the vault key are protected by a key in the
  **system keyring** (GNOME Keyring/KWallet) which is only read after a successful face check. If no keyring exists, face unlock is
  refused with an explanation and the PIN remains the only method — NEXUS never stores a key next to the data it protects.
* **LLM separation**: the vault module has no import path to the AI/memory layers. Vault requests (“show my GitHub token”) are intercepted
  by the rule engine *before* any model call and answered with “open the vault”; secrets are only revealed/copied inside the vault UI
  (clipboard auto-clears after 20 s). Messages that look like secrets (sk-…, ghp_…, AKIA…, private keys, `password=…`) are never stored,
  logged or sent to the model. All logs pass through a redaction filter.
* **Commands**: classified `safe / normal / destructive / blocked`. Read-only commands (`ls`, `git status`, `ros2 topic list`…) run
  directly (switchable); everything else shows an approval dialog; destructive ones (`rm`, `mv`, `sudo`, `apt remove`, `git reset --hard`,
  redirects `>`, …) need an explicit “I understand” tick; catastrophic ones (`rm -rf /`, `mkfs`, `dd of=/dev/…`, fork bombs) are refused. Headless default is *deny*. Every action is written to `audit.log`.
* **Offline**: no telemetry, no cloud calls. Chroma telemetry is disabled.

## 6. Configuration

All options are in **Settings** (persisted instantly) or `~/.config/nexus-assistant/config.json`: theme, FPS, Ollama host/model/context, voice
engines & wake word, thresholds (warn/critical/sustain per metric), reminder intervals, idle detection, vault timeouts, workspace
folders, backup schedule, briefing time, shell init (e.g. `source /opt/ros/humble/setup.bash`), safe-command policy, routines.

**Ctrl+Space note.** On Wayland an app cannot grab global keys, so the installer registers a GNOME custom shortcut that runs
`nexus --toggle` (talks to the running instance over a local socket). On X11 an in-process hook (pynput) is used too.
If Ctrl+Space collides with your input method, rebind it in *Settings → Keyboard → Shortcuts → NEXUS assistant*.

## 7. Performance design

* Monitoring runs on its own thread; 2 s sampling while the window is visible, 5 s when hidden; GPU polled every 2nd sample; process list every 5 s.
* The rule engine answers common requests without touching the LLM; the LLM is only loaded when needed and unloaded after `keep_alive`.
* Context is trimmed by character budget; RAG/memory retrieval is capped (top-k, similarity floor).
* Embeddings use Ollama if an embedding model exists, otherwise an offline feature-hashing embedder (zero extra RAM).
* The robot is pure `QPainter` (no graphics effects), 30 fps cap, 24 fps idle, 8 fps asleep, and **stops its timer when hidden**.
* All long operations (indexing, backups, drive health, routines, LLM, STT/TTS, camera) use worker threads; the GUI never blocks.
* Flood control: per-key cool-downs, hysteresis, sustained-duration rules, hourly budget, queueing of toasts (max 3 visible).
* Non-critical failures (Ollama down, no sensors, no GPU, no mic) are reported once and the rest keeps working.

## 8. Testing

```bash
. .venv/bin/activate && pip install -r requirements-dev.txt
pytest -q                                   # 21 tests (GUI tests run offscreen)
python -m nexus.tools.selftest              # capability report for THIS machine
```
Manual checklist: (1) *Reminders → Remind me now* → toast + robot reminder animation; (2) lower a threshold in Settings → Monitoring
(e.g. RAM warning 1 %) → animated warning with readings/advice; (3) *Vault → Create → Add → Lock → Unlock*; (4) *Settings → Voice → Test voice*;
(5) say “run command: rm test.txt” → approval dialog with red warning; (6) *Memory → Knowledge base → Add folder* then ask about your code.

## 9. Known limitations (honest list)

* **Wayland**: no active-window tracking, window management (wmctrl) or in-process global hot-keys — the GNOME shortcut route covers Ctrl+Space; app-usage stats need X11.
* **Face liveness** uses a single RGB camera: it defeats printed photos/static screens, not a high-quality live video replay. The PIN remains the root of trust; the vault is cryptographically protected by it.
* **Idle detection** needs `xprintidle` (X11) or GNOME Mutter; otherwise active time assumes you are present.
* **Drive health** needs `smartmontools` and usually root; without it NEXUS says “unsupported/permission” instead of guessing.
* **Intel GPUs** expose frequency only; AMD needs the `amdgpu` driver sysfs files; NVIDIA needs `nvidia-smi`.
* **SolidWorks** is a Windows application: NEXUS helps via your notes/docs/exported files (RAG), not by controlling it.
* Small local models can mis-follow the action protocol; actions are validated and risky ones always ask you first.

See `docs/TROUBLESHOOTING.md` and `docs/ARCHITECTURE.md`.
