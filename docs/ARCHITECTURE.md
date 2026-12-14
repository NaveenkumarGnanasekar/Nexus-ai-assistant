# Architecture

```
                         ┌──────────────────────── PySide6 UI (main thread) ────────────────────────┐
                         │ MainWindow · pages · RobotWidget · Toasts · Tray · FloatingAssistant      │
                         │ UiBridge (Qt signal) ◄── every bus event      ChatController / bg()       │
                         └───────────────▲───────────────────────────────┬──────────────────────────┘
                                         │ events                         │ calls
    ┌────────────────────────────────────┴────────────────────────────────▼──────────────────────────┐
    │ AppContext (service container)  ·  EventBus (thread-safe pub/sub)  ·  Scheduler (1 thread + pool)│
    ├────────────┬────────────┬─────────────┬─────────────┬───────────┬──────────┬────────────┬────────┤
    │ Assistant  │ Monitor    │ Notifier    │ Productivity│ Projects  │ Voice    │ Automation │ Vault  │
    │ router+LLM │ psutil/GPU │ flood ctrl  │ idle/focus  │ tasks     │ STT/TTS  │ classifier │ AES-GCM│
    ├────────────┴────────────┴─────────────┴─────────────┴───────────┴──────────┴────────────┴────────┤
    │ Memory (SQLite) · VectorStore (Chroma | SQLite fallback) · RAG · Calendar · Reports · Backup     │
    └───────────────────────────────────────────────────────────────────────────────────────────────────┘
                                   Ollama (HTTP, local)        Face (OpenCV)       Keyring
```

* **One process, many services.** Services never import the UI. They publish events (`monitor.sample`, `notify.show`, `ai.state`,
  `voice.state`, `project.changed`, …) on the `EventBus`; `UiBridge` re-emits them as a Qt signal so slots run on the GUI thread.
* **Request flow for a message**: guard (secret filter) → `IntentRouter` (regex rules, instant) → otherwise LLM with
  `system prompt + time + projects + preferences + semantic memories + RAG snippets + trimmed history` → streaming through a
  `StreamFilter` that hides `<action>` blocks → `execute_action` (whitelist, validated args) → persisted, debug sessions auto-remembered.
* **Notification flow**: monitor/productivity/projects → `NotificationCenter.notify()` (cool-down, hourly budget, focus) → DB →
  `notify.show` → `ToastManager` (+ robot reaction, optional speech) → user action → `notify.acked/postponed/dismissed` →
  productivity timers react.
* **Vault isolation**: `core/context.py` is the only place that holds both; `Vault` has no reference to `ai`, `memory`, `rag` or the bus payloads contain no secrets.
* **Extending**: add a rule in `services/intents.py`, an action in `Assistant.execute_action` (+ the prompt list), a metric in
  `SystemMonitor._values`/`ADVICE`, or a page in `ui/pages` and register it in `main_window.NAV`.

## Layout
```
nexus/
  app.py __main__.py           entry, single-instance socket, CLI (--hidden --toggle --show)
  core/    config events logsetup db scheduler context
  services/ ai assistant intents dateparse memory vectorstore rag projects notifications monitor productivity
            vault face_auth voice automation calendar reports backup hotkey startup
  ui/      theme icons widgets robot core dialogs shell main_window pages/*
  tools/   selftest fetch_models dump_defaults
tests/  scripts/(install uninstall run)  config/nexus.default.json  docs/
```
