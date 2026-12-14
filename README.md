<p align="center">
  <img src="docs/screenshots/banner.png" alt="NEXUS — private AI desktop assistant with an animated robot" width="100%">
</p>

<h1 align="center">NEXUS — Neural EXecutive Utility System</h1>

<p align="center">
  <b>A private AI desktop assistant for Ubuntu, led by an animated mobile robot.</b><br>
  Projects • Encrypted vault with face unlock • Laptop health • Reminders • Voice • Local RAG • Safe desktop automation
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="PySide6" src="https://img.shields.io/badge/GUI-PySide6%20(Qt)-41CD52?logo=qt&logoColor=white">
  <img alt="LLM" src="https://img.shields.io/badge/LLM-Groq%20%7C%20Ollama-F55036">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Ubuntu%2022.04%2B-E95420?logo=ubuntu&logoColor=white">
  <img alt="Vault" src="https://img.shields.io/badge/vault-AES--256--GCM-7B3FF2">
  <img alt="Tests" src="https://img.shields.io/badge/tests-26%20passing-brightgreen">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-blue">
</p>

<p align="center">
  <img src="docs/screenshots/robot-demo.gif" alt="NEXUS robot animations: idle, listening, thinking, speaking, reminder, warning, success, sleeping" width="260">
</p>

---

## Table of contents
1. [What is NEXUS?](#what-is-nexus)
2. [Feature tour](#feature-tour)
3. [Quick start](#quick-start)
4. [Things you can say](#things-you-can-say)
5. [Security & privacy](#security--privacy)
6. [Architecture](#architecture)
7. [Configuration](#configuration)
8. [Testing](#testing)
9. [Known limitations](#known-limitations)
10. [Roadmap](#roadmap)
11. [Contributing & license](#contributing--license)

---

## What is NEXUS?

NEXUS is **one integrated desktop application**, not a pile of scripts. A friendly animated robot is the face of an assistant that
understands your commands, remembers your projects, watches your laptop's health, nags you (politely) to drink water, protects your
passwords in an encrypted vault, and helps you debug robotics code (ROS 2, Nav2, TF2, URDF, Gazebo, OpenCV…).

* **Brain:** [Groq](https://groq.com) cloud models by default (very fast) — or fully offline with [Ollama](https://ollama.com). Switch any time; Ollama can also act as an automatic fallback.
* **Instant for everyday tasks:** a built-in rule engine handles tasks, reminders, notes, reports and system questions **without calling any model** — zero latency, works offline.
* **Private by design:** secrets live in a separate encrypted vault that the AI can never read; secret-looking text is never stored, logged or sent to a model.
* **Light on resources:** asynchronous monitoring, adaptive sampling, a pure-`QPainter` robot that stops rendering when hidden.

![Dashboard](docs/screenshots/dashboard-bright.png)

---

## Feature tour

### 1 · Interactive dashboard
Everything on the dashboard is live and clickable — nothing is decorative.

| Click this… | …to get |
|---|---|
| **CPU / GPU / Memory / Storage card** | a live detail window: history charts, per-core bars, VRAM, partitions, drive health |
| **Temperature gauges** | CPU/GPU temperature history (last minutes → last 24 h) with your warning/critical limits drawn in |
| **A project** | that project's tasks, milestones, history and memory |
| **A deadline** | the task editor |
| **A reminder** | postpone (10 min / 1 h / tomorrow) or dismiss; ✓ and ⏰ buttons reset/snooze water, break and stretch timers |
| **The robot** | the full conversation; the ring buttons start voice, open the vault, toggle focus mode, mute voice, open settings |
| **Vault status** | authentication (face or PIN) |

Responsive layout (3 → 2 → 1 columns), resizable window, side navigation (`Alt+1…9`), bright **or** dark theme.

<p align="center"><img src="docs/screenshots/dashboard-dark.png" width="85%" alt="Dark theme"></p>

### 2 · The animated robot
A differential-drive mobile robot drawn entirely with `QPainter`: two spinning wheels, a rotating LiDAR-style sensor, glowing antenna, and a digital face.
It is **not** a static illustration — it reacts to you and to the system:

| State | Behaviour |
|---|---|
| **Idle** | gentle bob, patrols left/right (wheels turn), blinks, eyes follow your mouse; excited when the cursor approaches |
| **Listening** | turns toward you, bigger eyes, ripple rings that follow your voice level |
| **Thinking** | squinting eyes, scan-line over the face, fast-spinning sensor, "…" dots |
| **Speaking** | animated mouth/equaliser driven by the audio level |
| **Reminder** | rolls toward the notification, bell bubble |
| **Warning** | amber slanted eyes, pulsing warning triangle |
| **Critical** | red alert: siren dome, shaking, red scan pattern (never overwritten by lower-priority animations) |
| **Success** | jumps, happy ^ ^ eyes, confetti |
| **Sleeping** | closed eyes, floating *z*, dimmed, 8 fps — wakes on any activity |

<p align="center"><img src="docs/screenshots/robot-moods.png" width="95%" alt="All robot moods"></p>

### 3 · AI brain, memory and local RAG
* **Providers:** Groq (default) or Ollama, selectable in *Settings → AI model*. Model list is auto-detected; streaming replies; reasoning (`<think>`) blocks are hidden.
* **Context-aware:** every request is enriched with the current time, your active projects, your preferences, **semantically recalled memories** and **snippets from your own docs/code** (RAG).
* **Persistent memory:** SQLite for structured data + a vector index (ChromaDB, with a built-in SQLite fallback). Debugging sessions are remembered automatically. Everything can be inspected, edited, pinned and deleted in the Memory page.
* **Actions, safely:** the model can create tasks/reminders/notes, search files, open apps or propose commands through a strict whitelisted `<action>` protocol; risky actions always ask you first.
* **Offline-capable embeddings:** Ollama embeddings if installed, otherwise a zero-download feature-hashing embedder.

![Chat](docs/screenshots/chat.png)

### 4 · Project, task & milestone manager
Multiple projects with category, priority, deadline, progress ring, **milestones**, **development history** (auto-logged) and **project-specific memory**.
Quick-add understands natural language — *"finish SLAM tuning by Friday, urgent"* — and the router answers questions like
*"Which project requires my attention today?"* using a scoring model (overdue, due soon, priority, stalled).

![Projects](docs/screenshots/projects.png)

### 5 · Productivity & wellbeing
* **Water, break and stretch reminders** based on *active* time (idle detection via `xprintidle`/GNOME Mutter), defaults 45 / 60 / 90 min, fully configurable.
* Natural breaks (idle ≥ 5 min) reset the timers; **Acknowledge** resets, **Postpone** delays by the chosen time, **Dismiss** resets.
* **Focus mode** mutes non-critical notifications for a chosen duration (critical alerts still break through).
* Work-session tracking, screen time, per-application usage (X11), custom reminders (one-off, repeating, scheduled) and an offline **calendar** with `.ics` import.

![Reminders](docs/screenshots/reminders.png)

### 6 · Laptop health monitoring
A background thread samples **CPU** (usage, per-core, frequency, load, temperature), **GPU** (NVIDIA via `nvidia-smi`, AMD via sysfs, Intel frequency), **RAM/swap**, **disks** (+ SMART health when available), **battery**, **uptime**, **network/internet**, and the busiest processes.
Every metric has configurable **warning / critical thresholds with sustained-duration rules and hysteresis**. When one is crossed NEXUS:

1. shows an **animated warning** (robot + toast),
2. **explains** the problem,
3. lists the **current readings** and top contributors,
4. suggests **corrective actions** (e.g. `colcon build --parallel-workers 2`, clean old ROS logs…),
5. keeps monitoring and re-notifies only after a cool-down.

Sampling slows automatically when the window is hidden. If a sensor does not exist (VMs, Intel GPUs…), the UI says so instead of guessing.

![System health](docs/screenshots/monitor.png)

<p align="center">
  <img src="docs/screenshots/toast-warning.png" width="32%" alt="Warning toast">
  <img src="docs/screenshots/toast-critical.png" width="32%" alt="Critical toast">
  <img src="docs/screenshots/toast-reminder.png" width="32%" alt="Reminder toast">
</p>

### 7 · Animated notification centre
Every important notification slides in with its **own mini-robot** matching the mood, plus **Got it / Later (5·10·30·60 min) / Dismiss**.
Flood control: per-key cool-downs, an hourly budget (default 14), focus mode, queueing (max 3 on screen). Critical alerts stay until you act.
Full history with filters and bulk actions:

![Notifications](docs/screenshots/notifications.png)

### 8 · Secure personal vault
For passwords, API keys, SSH credentials, tokens, project secrets and private notes.

<p align="center">
  <img src="docs/screenshots/vault-locked.png" width="48%" alt="Locked vault">
  <img src="docs/screenshots/vault-unlocked.png" width="48%" alt="Unlocked vault">
</p>

* **AES-256-GCM** per entry; random data key wrapped with a **scrypt** (N=2¹⁵) key derived from your PIN/password; wrong-PIN back-off; **auto-lock** (default 2 min) wipes the key from memory.
* **Face unlock (optional):** local OpenCV YuNet + SFace models with **active liveness** (random head-turn challenge + motion check). The face template and a second key wrap are protected by the **system keyring**; PIN always remains as fallback.
* **Strict LLM separation:** the vault has no code path to the AI layer. Requests like *"show my GitHub token"* are intercepted *before* any model call. Copy-to-clipboard auto-clears after 20 s; reveal auto-hides after 10 s. No plaintext secrets in logs.

### 9 · Voice interaction
* **Speech-to-text:** local `faster-whisper` (tiny/base/small). **Text-to-speech:** Piper neural voice, with `espeak-ng` fallback.
* **Wake word** (default "hey nexus", configurable) using energy-gated local listening — audio never leaves the machine; push-to-talk via the mic buttons.
* **Interruptible:** `Esc`, the mic button, the stop button or `Ctrl+Space` stop speech instantly.

### 10 · Desktop automation (with guard-rails)
Open applications (resolved from your `.desktop` files), launch a terminal in any folder, list/navigate directories, search files, create notes, manage windows (X11 `wmctrl`), list background apps, run named **routines**, and execute commands.
Every command is classified:

| Class | Examples | Behaviour |
|---|---|---|
| `safe` | `ls`, `git status`, `ros2 topic list` | runs directly (switchable) |
| `normal` | `python3 train.py` | approval dialog |
| `destructive` | `rm`, `mv`, `sudo`, `apt remove`, `git reset --hard`, redirects | approval + "I understand" tick |
| `blocked` | `rm -rf /`, `mkfs`, `dd of=/dev/…`, fork bombs | refused |

Headless default is **deny**; every action is written to an audit log.

### 11 · Memory & knowledge base
Inspect, search (semantically), edit, pin and delete every memory; browse past conversations; manage indexed workspaces (ROS 2 packages are detected automatically); keep Markdown notes — all indexed for local semantic search.

![Memory](docs/screenshots/memory.png)

### 12 · Reports & morning briefing
Deterministic (no tokens used): **morning briefing** (attention ranking, due today, calendar, yesterday's recap, laptop status), **daily** and **weekly** reports, **performance** report (24 h CPU/RAM/temperature stats, alerts) and **application usage**. Read aloud, save as note, or export `.md`.

![Reports](docs/screenshots/reports.png)

### 13 · Floating assistant, tray & global shortcut
`Ctrl+Space` summons a small always-on-top assistant with its own robot; closing the main window keeps NEXUS in the **system tray**; it can **start with Ubuntu**.
On Wayland the installer registers a GNOME shortcut that runs `nexus --toggle` (single-instance via a local socket).

<p align="center"><img src="docs/screenshots/floating.png" width="40%" alt="Floating assistant"></p>

### 14 · Everything configurable
Themes, robot frame-rate, thresholds, reminder intervals, AI provider/model/API key, voice engines, vault timeouts, workspace folders, backups, briefing time, shell init (e.g. `source /opt/ros/humble/setup.bash`), command policy… all persisted instantly.

<p align="center">
  <img src="docs/screenshots/settings-ai.png" width="48%" alt="AI settings">
  <img src="docs/screenshots/settings-monitoring.png" width="48%" alt="Monitoring thresholds">
</p>

Plus: automatic **backups** (rotated zips; the vault stays encrypted inside), **clipboard assistant** (opt-in; never reads secret-looking text), offline operation, auto-recovery from non-critical failures.

---

## Quick start

> Tested target: **Ubuntu 22.04 / 24.04**, Python 3.10+.

```bash
git clone https://github.com/<your-username>/nexus-ai-assistant.git
cd nexus-ai-assistant
conda deactivate 2>/dev/null || true      # use the system Python, not conda
bash scripts/install.sh                   # --no-voice to skip voice downloads, --with-ollama for local models
~/.local/bin/nexus                        # or launch "NEXUS" from the app menu
```

**Connect the brain (Groq):**
1. Create a key at <https://console.groq.com> → *API Keys*.
2. In NEXUS open **Settings → AI model**, paste it, press **Save key** then **Test connection**
   (or run `python -m nexus.tools.set_key groq`, or export `GROQ_API_KEY`).
3. Pick a model (default `llama-3.3-70b-versatile`).

> ⚠ Never paste the key into the chat. NEXUS blocks messages that look like keys and stores the key in the system keyring (or a mode-600 file) — never in `config.json`, logs or prompts.

**Fully offline instead:** run the installer with `--with-ollama` (or install [Ollama](https://ollama.com) yourself), then choose *Provider → Ollama* in Settings.

Manual install: `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && pip install -e . --no-deps && python -m nexus.tools.fetch_models && python -m nexus.tools.setup_desktop`

Check your machine: `python -m nexus.tools.selftest` prints what works and how to fix what doesn't.

---

## Things you can say

Handled instantly by the rule engine (no model call):

```text
Create a task to complete my AMR navigation implementation by Sunday
Show all my pending robotics tasks          Which project requires my attention today?
What was I working on yesterday?            Mark "Calibrate LiDAR TF" as done
Remind me to stretch in 30 minutes          Start focus mode 50 minutes
Remember that the lidar frame is base_scan  Take a note: Nav2 params that worked …
How is my laptop?                           Morning briefing · Daily report · Weekly report
Open terminal · Open firefox                Find file nav2_params
Run command: ros2 topic list                Show the structure of ~/ros2_ws
Search docs for costmap inflation           Back up now · Switch model to llama
```

Anything else goes to the model with memory and document context — e.g. paste a traceback:

```text
tf2_ros.LookupException: "base_link" passed to lookupTransform argument target_frame does not exist
```

**Shortcuts:** `Ctrl+Space` floating assistant · `Alt+1…9` pages · `Esc` stop generating/speaking.

---

## Security & privacy

| Topic | How NEXUS handles it |
|---|---|
| Vault encryption | AES-256-GCM per entry, scrypt-wrapped data key, `0600` file, throttled attempts, auto-lock |
| Face unlock | local OpenCV models, random head-turn liveness, template + key wrap protected by OS keyring; refused if no keyring |
| AI never sees secrets | vault is isolated from AI/memory code; vault requests are answered by the rule engine; secret-looking text is dropped before storage/LLM/logs |
| API keys | system keyring or `0600` file — never in config/logs/prompts |
| Cloud use | with **Groq** your messages (and, if enabled, retrieved snippets) go to Groq. Turn off *"Send retrieved memories & document snippets"* or switch to **Ollama** for fully local operation |
| Commands | `safe / normal / destructive / blocked` classifier, confirmations, audit log |
| Telemetry | none (ChromaDB telemetry is disabled) |

---

## Architecture

```
┌────────────────────── PySide6 UI (main thread) ──────────────────────┐
│ MainWindow · pages · RobotWidget · Toasts · Tray · FloatingAssistant  │
│ UiBridge (Qt signal) ◄── every bus event     ChatController / bg()    │
└───────────────▲──────────────────────────────────┬────────────────────┘
                │ events                            │ calls
┌───────────────┴──────────────────────────────────▼────────────────────┐
│ AppContext · EventBus (thread-safe pub/sub) · Scheduler (thread+pool)  │
├──────────┬─────────┬──────────┬────────────┬─────────┬───────┬────────┤
│Assistant │ Monitor │ Notifier │Productivity│Projects │ Voice │ Vault  │
│rules+LLM │ psutil  │ flood    │ idle/focus │ tasks   │STT/TTS│AES-GCM │
├──────────┴─────────┴──────────┴────────────┴─────────┴───────┴────────┤
│ SQLite memory · VectorStore (Chroma | SQLite) · RAG · Calendar · Backup│
└────────────────────────────────────────────────────────────────────────┘
        Groq API | Ollama (local)      OpenCV face      OS keyring
```

```
nexus/
  app.py __main__.py            entry point, single-instance socket, CLI (--hidden --toggle --show)
  core/      config events logsetup db scheduler context
  services/  ai (Groq+Ollama) assistant intents dateparse memory vectorstore rag projects notifications
             monitor productivity vault face_auth voice automation calendar reports backup hotkey startup secrets_store
  ui/        theme icons widgets robot core dialogs shell main_window pages/*
  tools/     selftest fetch_models set_key setup_desktop dump_defaults
tests/  scripts/  config/nexus.default.json  docs/
```

Details: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · Problems? [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md)

---

## Configuration

Settings live in `~/.config/nexus-assistant/config.json` (defaults: [`config/nexus.default.json`](config/nexus.default.json)); data in `~/.local/share/nexus-assistant/`; notes and backups in `~/NEXUS/`.
Most options are in the **Settings** page and apply immediately.

---

## Testing

```bash
. .venv/bin/activate && pip install -r requirements-dev.txt
pytest -q                          # 26 tests; GUI tests run offscreen (no display needed)
python -m nexus.tools.selftest     # capability report for this machine
```

The suite covers date parsing, the natural-language router, notification flood control, command-safety classification, vault encryption, RAG,
backups, reports, a **mock-Ollama** and a **mock-Groq (SSE)** end-to-end run (streaming, `<think>` stripping, actions, error handling) and headless GUI tests that open every page and dialog.

---

## Known limitations

* **Wayland:** no active-window tracking / `wmctrl`, no in-process global hotkeys (the GNOME shortcut route covers `Ctrl+Space`).
* **Face liveness** uses one RGB camera: it defeats photos and static screens, not a high-quality live video replay. The PIN remains the cryptographic root of trust.
* **Idle detection** needs `xprintidle` (X11) or GNOME Mutter; **drive health** needs `smartmontools` (and usually root); **Intel GPUs** expose frequency only.
* **SolidWorks** is a Windows application — NEXUS helps through your notes/docs/exports, it doesn't control it.
* Small local models can mis-follow the action protocol; actions are validated and risky ones always ask first.
* Hardware-dependent paths (microphone, camera, GPU telemetry, tray, global shortcut) are defensive and report their status, but vary by machine — please open an issue with your `selftest` output.

## Roadmap
- [ ] Groq Whisper as optional cloud speech-to-text
- [ ] Plugin system for custom intents/actions
- [ ] ROS 2 integration node (publish robot-status topics, `ros2 doctor` helper)
- [ ] Packaged `.deb` / AppImage
- [ ] Wayland-native window and idle APIs

## Contributing & license
Issues and PRs are welcome — run `pytest` and keep services free of UI imports (they talk through the `EventBus`).
Licensed under the **MIT License** (see [`LICENSE`](LICENSE)).
