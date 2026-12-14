"""Asynchronous laptop health monitoring with thresholds, hysteresis and corrective advice."""
from __future__ import annotations

import glob
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import psutil

from ..core.db import now_iso

log = logging.getLogger("nexus.monitor")


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except Exception:
        return None


class GpuProbe:
    """NVIDIA via nvidia-smi, AMD/Intel via sysfs. Reports limitations instead of failing."""

    def __init__(self):
        self.kind = None
        self.note = ""
        if shutil.which("nvidia-smi"):
            self.kind = "nvidia"
        else:
            for card in sorted(glob.glob("/sys/class/drm/card[0-9]/device")):
                v = _read(card + "/vendor")
                if v == "0x1002":
                    self.kind, self.path = "amd", card
                    break
                if v == "0x8086" and not self.kind:
                    self.kind, self.path = "intel", card
        if not self.kind:
            self.note = "No supported GPU interface found (install NVIDIA drivers/nvidia-smi or use an AMD/Intel GPU)."
        elif self.kind == "intel":
            self.note = "Intel GPU: only frequency is exposed without root (no usage/temperature)."

    def sample(self) -> dict | None:
        try:
            if self.kind == "nvidia":
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,clocks.gr",
                     "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout.strip().splitlines()
                if not out:
                    return None
                p = [x.strip() for x in out[0].split(",")]
                f = lambda s: None if "N/A" in s or not s else float(s)
                return {"name": p[0], "usage": f(p[1]), "temp": f(p[2]), "mem_used": (f(p[3]) or 0) * 2**20,
                        "mem_total": (f(p[4]) or 0) * 2**20, "power": f(p[5]), "clock": f(p[6]), "vendor": "NVIDIA"}
            if self.kind == "amd":
                d = self.path
                t = None
                for h in glob.glob(d + "/hwmon/hwmon*/temp1_input"):
                    v = _read(h)
                    t = float(v) / 1000 if v else None
                used, tot = _read(d + "/mem_info_vram_used"), _read(d + "/mem_info_vram_total")
                busy = _read(d + "/gpu_busy_percent")
                return {"name": "AMD GPU", "usage": float(busy) if busy else None, "temp": t,
                        "mem_used": float(used) if used else 0, "mem_total": float(tot) if tot else 0,
                        "power": None, "clock": None, "vendor": "AMD"}
            if self.kind == "intel":
                mhz = _read(self.path + "/gt_cur_freq_mhz") or _read(self.path + "/../gt_cur_freq_mhz")
                return {"name": "Intel GPU", "usage": None, "temp": None, "mem_used": 0, "mem_total": 0,
                        "power": None, "clock": float(mhz) if mhz else None, "vendor": "Intel"}
        except Exception:
            log.debug("gpu sample failed", exc_info=True)
        return None


ADVICE = {
    "cpu_temp": ["Make sure the vents are not blocked and the fan is spinning; lift the laptop for airflow.",
                 "Pause heavy jobs (Gazebo, colcon builds, video encoding) until it cools down.",
                 "Switch to a lower power profile: powerprofilesctl set power-saver.",
                 "If it keeps happening, clean the fans/heatsink or renew thermal paste."],
    "cpu_usage": ["Close or pause the top CPU processes listed above.",
                  "Limit build parallelism: colcon build --parallel-workers 2.",
                  "Check for runaway processes with htop and restart them."],
    "gpu_temp": ["Close GPU-heavy apps (Gazebo, RViz, browsers with WebGL).", "Improve airflow / use a cooling pad.",
                 "Lower GPU load by reducing simulation real-time factor or rendering quality."],
    "gpu_mem": ["Close applications using GPU memory (check nvidia-smi).",
                "Use a smaller model or lower resolution in Gazebo/vision nodes."],
    "ram": ["Close memory-hungry applications listed above (browser tabs, IDEs, simulators).",
            "Stop unused ROS 2 nodes and containers.", "Consider enabling zram: sudo apt install zram-config."],
    "swap": ["Memory pressure is high - close heavy applications to stop swapping.",
             "Restart long-running processes that leak memory."],
    "disk": ["Clean the apt cache: sudo apt clean && sudo apt autoremove.",
             "Delete old ROS build artefacts (build/, install/, log/) in unused workspaces and ~/.ros/log.",
             "Find large folders: du -xh --max-depth=1 ~ | sort -h | tail."],
    "battery": ["Plug in the charger.", "Enable power saver mode and lower the screen brightness.",
                "Save your work - the laptop may suspend soon."],
}
TITLES = {"cpu_temp": "CPU temperature", "cpu_usage": "CPU usage", "gpu_temp": "GPU temperature",
          "gpu_mem": "GPU memory", "ram": "Memory (RAM)", "swap": "Swap usage", "disk": "Disk space",
          "battery": "Battery level"}
UNITS = {"cpu_temp": "°C", "gpu_temp": "°C", "battery": "%"}


class SystemMonitor:
    def __init__(self, db, bus, cfg, notifier):
        self.db, self.bus, self.cfg, self.notifier = db, bus, cfg, notifier
        self.gpu = GpuProbe()
        self.history: deque[dict] = deque(maxlen=2000)
        self.latest: dict = {}
        self.ui_visible = True
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._procs: dict[int, psutil.Process] = {}
        self._top: list[dict] = []
        self._top_ts = 0.0
        self._online = True
        self._online_ts = 0.0
        self._net_prev = None
        self._last_persist = 0.0
        self._state: dict[str, dict] = {}
        self._tick = 0
        self._gpu_cache = None
        self._smart_cache: dict = {}
        self.notes: list[str] = []

    # lifecycle -----------------------------------------------------------
    def start(self):
        psutil.cpu_percent(None, percpu=True)
        self._thread = threading.Thread(target=self._loop, name="nexus-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def set_ui_visible(self, v: bool):
        self.ui_visible = v

    def _loop(self):
        while not self._stop.is_set():
            t0 = time.time()
            try:
                s = self.sample()
                self.latest = s
                self.history.append(s)
                self.bus.publish("monitor.sample", s)
                self._evaluate(s)
                self._persist(s)
            except Exception:
                log.exception("monitor tick failed")
            iv = self.cfg.get("monitor.interval", 2.0) if self.ui_visible else self.cfg.get("monitor.background_interval", 5.0)
            self._stop.wait(max(0.5, iv - (time.time() - t0)))

    # sampling ------------------------------------------------------------
    def _cpu_temp(self) -> float | None:
        try:
            temps = psutil.sensors_temperatures()
        except Exception:
            return None
        for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal", "acpitz"):
            ents = temps.get(key)
            if ents:
                pkg = [e.current for e in ents if "package" in (e.label or "").lower() or (e.label or "") == "Tctl"]
                return float(pkg[0] if pkg else max(e.current for e in ents))
        vals = [e.current for ents in temps.values() for e in ents]
        return float(max(vals)) if vals else None

    def _procs_top(self) -> list[dict]:
        if time.time() - self._top_ts < 5 and self._top:
            return self._top
        rows = []
        alive = set()
        for p in psutil.process_iter(["pid", "name", "memory_percent"]):
            try:
                pid = p.info["pid"]
                alive.add(pid)
                pr = self._procs.get(pid)
                if pr is None:
                    pr = self._procs[pid] = p
                    pr.cpu_percent(None)
                    cpu = 0.0
                else:
                    cpu = pr.cpu_percent(None)
                rows.append({"pid": pid, "name": p.info["name"] or "?", "cpu": cpu, "mem": p.info["memory_percent"] or 0.0})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        for pid in list(self._procs):
            if pid not in alive:
                self._procs.pop(pid, None)
        self._top_all = rows
        self._top = sorted(rows, key=lambda r: (r["cpu"], r["mem"]), reverse=True)[:12]
        self._top_ts = time.time()
        return self._top

    def _check_online(self) -> bool:
        if time.time() - self._online_ts < 15:
            return self._online
        self._online_ts = time.time()
        ok = False
        for host in (("1.1.1.1", 53), ("8.8.8.8", 53)):
            try:
                socket.create_connection(host, timeout=1.2).close()
                ok = True
                break
            except OSError:
                continue
        if ok != self._online:
            self._online = ok
            self.bus.publish("net.changed", {"online": ok})
            self.notifier.notify("info" if ok else "warning", "network",
                                 "Internet connection restored" if ok else "Internet connection lost",
                                 "NEXUS keeps working offline. Local AI, memory and tools are unaffected."
                                 if not ok else "You are back online.", cooldown=30)
        return ok

    def sample(self) -> dict:
        self._tick += 1
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        per = psutil.cpu_percent(None, percpu=True)
        freq = psutil.cpu_freq()
        try:
            load = os.getloadavg()
        except OSError:
            load = (0, 0, 0)
        disks, seen = [], set()
        for part in psutil.disk_partitions(all=False):
            if part.device in seen or part.fstype in ("squashfs", "tmpfs", "overlay", "iso9660") or "/snap/" in part.mountpoint:
                continue
            seen.add(part.device)
            try:
                u = psutil.disk_usage(part.mountpoint)
                disks.append({"mount": part.mountpoint, "device": part.device, "fstype": part.fstype,
                              "percent": u.percent, "free": u.free, "total": u.total, "used": u.used})
            except OSError:
                pass
        bat = None
        try:
            b = psutil.sensors_battery()
            if b:
                bat = {"percent": b.percent, "charging": bool(b.power_plugged),
                       "secs_left": b.secsleft if b.secsleft and b.secsleft > 0 else None}
        except Exception:
            pass
        if self._tick % 2 == 1 or self._gpu_cache is None:
            self._gpu_cache = self.gpu.sample() if self.gpu.kind else None
        io = psutil.net_io_counters()
        now = time.time()
        up = down = 0.0
        if self._net_prev:
            dt = max(0.1, now - self._net_prev[0])
            up, down = (io.bytes_sent - self._net_prev[1]) / dt, (io.bytes_recv - self._net_prev[2]) / dt
        self._net_prev = (now, io.bytes_sent, io.bytes_recv)
        top = self._procs_top()
        temp = self._cpu_temp()
        return {
            "ts": now,
            "cpu": {"usage": sum(per) / max(1, len(per)), "per_core": per, "freq": freq.current if freq else None,
                    "freq_max": freq.max if freq else None, "load": load, "temp": temp,
                    "cores": psutil.cpu_count(logical=False) or 0, "threads": psutil.cpu_count() or 0},
            "gpu": self._gpu_cache,
            "ram": {"percent": vm.percent, "used": vm.used, "available": vm.available, "total": vm.total},
            "swap": {"percent": sw.percent, "used": sw.used, "total": sw.total},
            "disks": disks, "battery": bat, "uptime": now - psutil.boot_time(),
            "net": {"online": self._check_online(), "up_bps": up, "down_bps": down},
            "procs": top, "proc_count": len(getattr(self, "_top_all", [])),
            "notes": {"cpu_temp": None if temp is not None else "CPU temperature sensor not available on this system",
                      "gpu": self.gpu.note},
        }

    # thresholds ----------------------------------------------------------
    def _values(self, s: dict) -> dict[str, float]:
        v: dict[str, float] = {}
        if s["cpu"]["temp"] is not None:
            v["cpu_temp"] = s["cpu"]["temp"]
        v["cpu_usage"] = s["cpu"]["usage"]
        g = s.get("gpu")
        if g:
            if g.get("temp") is not None:
                v["gpu_temp"] = g["temp"]
            if g.get("mem_total"):
                v["gpu_mem"] = 100.0 * g["mem_used"] / g["mem_total"]
        v["ram"] = s["ram"]["percent"]
        if s["swap"]["total"]:
            v["swap"] = s["swap"]["percent"]
        for d in s["disks"]:
            v["disk:" + d["mount"]] = d["percent"]
        b = s["battery"]
        if b and not b["charging"]:
            v["battery"] = b["percent"]
        return v

    def _evaluate(self, s: dict) -> None:
        th = self.cfg.get("monitor.thresholds", {})
        for key, val in self._values(s).items():
            metric = key.split(":")[0]
            c = th.get(metric)
            if not c:
                continue
            low = metric == "battery"
            lvl = 0
            if (val <= c["crit"]) if low else (val >= c["crit"]):
                lvl = 2
            elif (val <= c["warn"]) if low else (val >= c["warn"]):
                lvl = 1
            st = self._state.setdefault(key, {"since": None, "level": 0, "last": 0.0})
            now = time.time()
            if lvl == 0:
                hyst = 3 if not low else -3
                if (val < c["warn"] - hyst if not low else val > c["warn"] - hyst) or st["level"] == 0:
                    if st["level"]:
                        self.bus.publish("monitor.recovered", {"metric": key})
                    st.update(since=None, level=0)
                continue
            if st["since"] is None:
                st["since"] = now
            if now - st["since"] < c.get("sustain", 0):
                continue
            renotify = self.cfg.get("monitor.renotify_crit_seconds" if lvl == 2 else "monitor.renotify_warn_seconds", 600)
            if lvl > st["level"] or now - st["last"] > renotify:
                st["level"], st["last"] = lvl, now
                self._alert(key, metric, lvl, val, s, c)
            st["level"] = lvl

    def _alert(self, key, metric, lvl, val, s, c):
        unit = UNITS.get(metric, "%")
        label = TITLES[metric] + (f" ({key.split(':', 1)[1]})" if ":" in key else "")
        word = "critical" if lvl == 2 else "high" if metric != "battery" else "low"
        limit = c["crit"] if lvl == 2 else c["warn"]
        top = ", ".join(f"{p['name']} ({p['cpu']:.0f}% CPU)" if metric in ("cpu_usage", "cpu_temp")
                        else f"{p['name']} ({p['mem']:.1f}% RAM)" for p in
                        sorted(s["procs"], key=lambda p: p["cpu"] if metric in ("cpu_usage", "cpu_temp") else p["mem"], reverse=True)[:3])
        readings = f"{label}: {val:.0f}{unit} (limit {limit}{unit})"
        if metric in ("cpu_temp", "cpu_usage"):
            readings += f" | CPU {s['cpu']['usage']:.0f}% @ {((s['cpu']['freq'] or 0) / 1000):.1f} GHz"
        if metric in ("ram", "swap"):
            readings += f" | RAM {s['ram']['percent']:.0f}%, swap {s['swap']['percent']:.0f}%"
        explain = {
            "cpu_temp": "Your CPU is running hotter than the limit you configured; sustained heat can throttle performance and shorten hardware life.",
            "cpu_usage": "The CPU has been almost fully loaded for a while, which makes everything feel slow.",
            "gpu_temp": "Your GPU is hotter than the configured limit.", "gpu_mem": "GPU memory is nearly full; new GPU work may fail.",
            "ram": "Available memory is running low; the system may start swapping and slow down.",
            "swap": "The system is relying heavily on swap, which is much slower than RAM.",
            "disk": "This drive is almost full; builds, logs and updates may start failing.",
            "battery": "The battery is running low and you are on battery power."}[metric]
        steps = list(ADVICE[metric])
        body = f"{explain}\nCurrent readings: {readings}" + (f"\nTop contributors: {top}" if top and metric not in ("disk", "battery") else "") + \
               "\nSuggested actions:\n" + "\n".join(f"• {a}" for a in steps[:4])
        self.notifier.notify("critical" if lvl == 2 else "warning", "system",
                             f"{label} is {word}", body, key=f"sys:{key}:{lvl}", cooldown=60,
                             data={"metric": key, "value": val, "readings": readings})

    def _persist(self, s: dict):
        if time.time() - self._last_persist < 60:
            return
        self._last_persist = time.time()
        g = s.get("gpu") or {}
        root = next((d for d in s["disks"] if d["mount"] == "/"), None)
        try:
            self.db.execute("INSERT OR REPLACE INTO metrics VALUES(?,?,?,?,?,?,?,?)",
                            (now_iso(), s["cpu"]["usage"], s["ram"]["percent"], g.get("usage"), s["cpu"]["temp"],
                             g.get("temp"), root["percent"] if root else None, (s["battery"] or {}).get("percent")))
            self.db.execute("DELETE FROM metrics WHERE ts < datetime('now','localtime','-14 days')")
        except Exception:
            log.debug("metric persist failed", exc_info=True)

    # queries -------------------------------------------------------------
    def series(self, getter, seconds: int | None = None) -> list[tuple[float, float]]:
        cutoff = time.time() - seconds if seconds else 0
        out = []
        for s in list(self.history):
            if s["ts"] >= cutoff:
                try:
                    v = getter(s)
                except Exception:
                    v = None
                if v is not None:
                    out.append((s["ts"], float(v)))
        return out

    def persisted(self, column: str, hours: int = 24) -> list[tuple[str, float]]:
        if column not in ("cpu", "ram", "gpu", "cpu_temp", "gpu_temp", "disk", "battery"):
            return []
        rows = self.db.query(f"SELECT ts, {column} AS v FROM metrics WHERE {column} IS NOT NULL AND ts >= datetime('now','localtime',?) ORDER BY ts",
                             (f"-{hours} hours",))
        return [(r["ts"], r["v"]) for r in rows]

    def drive_health(self) -> list[dict]:
        if time.time() - self._smart_cache.get("ts", 0) < 3600 and "rows" in self._smart_cache:
            return self._smart_cache["rows"]
        rows = []
        exe = shutil.which("smartctl")
        devs = sorted({re_dev for re_dev in (d["device"] for d in self.latest.get("disks", [])) if re_dev.startswith("/dev/")})
        for dev in devs:
            base = dev.rstrip("0123456789")
            if "nvme" in base and base.endswith("p"):
                base = base[:-1]
            if not exe:
                rows.append({"device": base, "status": "unsupported", "detail": "Install smartmontools (sudo apt install smartmontools) to read drive health."})
                continue
            try:
                out = subprocess.run([exe, "-H", base], capture_output=True, text=True, timeout=8)
                txt = out.stdout + out.stderr
                if "PASSED" in txt or "OK" in txt.split("result:")[-1][:20]:
                    rows.append({"device": base, "status": "healthy", "detail": "SMART overall-health: PASSED"})
                elif "FAILED" in txt:
                    rows.append({"device": base, "status": "failing", "detail": "SMART reports FAILING - back up data now."})
                else:
                    rows.append({"device": base, "status": "unknown", "detail": "Permission denied or unsupported (try: sudo smartctl -H " + base + ")"})
            except Exception as e:
                rows.append({"device": base, "status": "unknown", "detail": str(e)})
        seen, uniq = set(), []
        for r in rows:
            if r["device"] not in seen:
                seen.add(r["device"]); uniq.append(r)
        self._smart_cache = {"ts": time.time(), "rows": uniq}
        return uniq

    def summary_text(self) -> str:
        s = self.latest
        if not s:
            return "Monitoring is starting up - no readings yet."
        c, r = s["cpu"], s["ram"]
        parts = [f"CPU {c['usage']:.0f}%" + (f" at {c['temp']:.0f}°C" if c["temp"] is not None else " (temperature sensor unavailable)")]
        g = s.get("gpu")
        parts.append(f"GPU {g['usage']:.0f}%" + (f" at {g['temp']:.0f}°C" if g.get("temp") is not None else "") if g and g.get("usage") is not None
                     else ("GPU: " + (self.gpu.note or "not detected")))
        parts.append(f"RAM {r['percent']:.0f}% ({r['used'] / 2**30:.1f}/{r['total'] / 2**30:.1f} GB), swap {s['swap']['percent']:.0f}%")
        root = next((d for d in s["disks"] if d["mount"] == "/"), s["disks"][0] if s["disks"] else None)
        if root:
            parts.append(f"disk {root['percent']:.0f}% used ({root['free'] / 2**30:.0f} GB free)")
        if s["battery"]:
            parts.append(f"battery {s['battery']['percent']:.0f}% ({'charging' if s['battery']['charging'] else 'on battery'})")
        parts.append(f"uptime {int(s['uptime'] // 3600)}h {int(s['uptime'] % 3600 // 60)}m")
        parts.append("online" if s["net"]["online"] else "offline")
        return ", ".join(parts)
