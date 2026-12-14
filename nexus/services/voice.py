"""Voice: local speech-to-text (faster-whisper), wake word, and text-to-speech (Piper / espeak-ng)."""
from __future__ import annotations

import difflib
import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("nexus.voice")
RATE = 16000


class VoiceService:
    def __init__(self, cfg, bus):
        self.cfg, self.bus = cfg, bus
        self._models: dict[str, object] = {}
        self._tts: list[subprocess.Popen] = []
        self._stop_listen = threading.Event()
        self._wake_thread: threading.Thread | None = None
        self._busy = threading.Lock()
        self.state = "idle"
        self.muted = False

    # capabilities --------------------------------------------------------
    def stt_status(self) -> tuple[bool, str]:
        try:
            import faster_whisper  # noqa: F401
            import sounddevice as sd
            if not sd.query_devices(kind="input"):
                return False, "No microphone detected."
        except ImportError as e:
            return False, f"Missing Python package: {e.name} (pip install faster-whisper sounddevice)"
        except Exception as e:
            return False, f"Audio input unavailable: {e}"
        return True, "ready"

    def tts_engine(self) -> str | None:
        want = self.cfg.get("voice.tts_engine", "auto")
        model = self.cfg.get("voice.piper_model", "")
        piper = shutil.which("piper") or shutil.which("piper-tts")
        if want in ("auto", "piper") and piper and model and Path(model).expanduser().exists() and shutil.which("aplay"):
            return "piper"
        if want in ("auto", "espeak") and (shutil.which("espeak-ng") or shutil.which("espeak")):
            return "espeak"
        if want in ("auto", "spd") and shutil.which("spd-say"):
            return "spd"
        return None

    def tts_status(self) -> tuple[bool, str]:
        e = self.tts_engine()
        return (True, e) if e else (False, "No speech engine found. Install Piper (see README) or: sudo apt install espeak-ng")

    def _set(self, state: str):
        self.state = state
        self.bus.publish("voice.state", {"state": state})

    # TTS -----------------------------------------------------------------
    @staticmethod
    def _speakable(text: str) -> str:
        text = re.sub(r"```.*?```", " code omitted. ", text, flags=re.S)
        text = re.sub(r"[*_`#>|]+", "", text)
        text = re.sub(r"https?://\S+", "link", text)
        return re.sub(r"\s+", " ", text).strip()[:1500]

    def speak(self, text: str, block: bool = False):
        if self.muted:
            return
        eng = self.tts_engine()
        text = self._speakable(text)
        if not eng or not text:
            return
        self.stop_speaking()

        def run():
            self._set("speaking")
            try:
                if eng == "piper":
                    exe = shutil.which("piper") or shutil.which("piper-tts")
                    p1 = subprocess.Popen([exe, "--model", str(Path(self.cfg.get("voice.piper_model")).expanduser()), "--output-raw"],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    p2 = subprocess.Popen(["aplay", "-q", "-r", "22050", "-f", "S16_LE", "-t", "raw", "-"], stdin=p1.stdout,
                                          stderr=subprocess.DEVNULL)
                    self._tts = [p1, p2]
                    p1.stdin.write(text.encode()); p1.stdin.close()
                    p2.wait()
                elif eng == "espeak":
                    p = subprocess.Popen([shutil.which("espeak-ng") or "espeak", "-s", "165", text], stderr=subprocess.DEVNULL)
                    self._tts = [p]; p.wait()
                else:
                    p = subprocess.Popen(["spd-say", "-w", text]); self._tts = [p]; p.wait()
            except Exception:
                log.exception("tts failed")
            finally:
                self._tts = []
                self._set("idle")

        t = threading.Thread(target=run, daemon=True, name="nexus-tts")
        t.start()
        if block:
            t.join()

    def stop_speaking(self):
        for p in list(self._tts):
            try:
                p.terminate()
            except Exception:
                pass
        self._tts = []

    @property
    def speaking(self) -> bool:
        return bool(self._tts)

    # STT -----------------------------------------------------------------
    def _model(self, name: str):
        if name not in self._models:
            from faster_whisper import WhisperModel
            self._models[name] = WhisperModel(name, device="cpu", compute_type="int8")
        return self._models[name]

    def transcribe(self, audio: np.ndarray, model: str | None = None) -> str:
        m = self._model(model or self.cfg.get("voice.stt_model", "base.en"))
        segs, _ = m.transcribe(audio, language=self.cfg.get("voice.language", "en"), vad_filter=True, beam_size=1)
        return " ".join(s.text.strip() for s in segs).strip()

    def _record_utterance(self, max_seconds: float, wait_speech: float) -> np.ndarray | None:
        import sounddevice as sd
        thr = float(self.cfg.get("voice.vad_threshold", 0.012))
        chunk = int(RATE * 0.1)
        buf, started, silent, t0 = [], False, 0, time.time()
        dev = self.cfg.get("voice.input_device")
        with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=chunk, device=dev) as st:
            while time.time() - t0 < max_seconds and not self._stop_listen.is_set():
                data, _ = st.read(chunk)
                x = data[:, 0]
                rms = float(np.sqrt(np.mean(x ** 2)))
                self.bus.publish("voice.level", {"rms": rms})
                if rms > thr:
                    started, silent = True, 0
                elif started:
                    silent += 1
                if started:
                    buf.append(x.copy())
                    if silent >= 8:  # ~0.8 s of silence ends the utterance
                        break
                elif time.time() - t0 > wait_speech:
                    return None
        return np.concatenate(buf) if buf else None

    def listen_once(self) -> str:
        """Push-to-talk / mic button: record one utterance and return its transcript."""
        ok, why = self.stt_status()
        if not ok:
            self.bus.publish("voice.error", {"message": why})
            return ""
        if not self._busy.acquire(blocking=False):
            return ""
        try:
            self.stop_speaking()
            self._stop_listen.clear()
            self._set("listening")
            audio = self._record_utterance(float(self.cfg.get("voice.max_record_seconds", 15)), wait_speech=6.0)
            if audio is None:
                return ""
            self._set("transcribing")
            text = self.transcribe(audio)
            self.bus.publish("voice.transcript", {"text": text, "wake": False})
            return text
        except Exception as e:
            log.exception("listen failed")
            self.bus.publish("voice.error", {"message": str(e)})
            return ""
        finally:
            self._set("idle")
            self._busy.release()

    def cancel_listen(self):
        self._stop_listen.set()

    # wake word -----------------------------------------------------------
    def _wake_match(self, text: str) -> str | None:
        wake = self.cfg.get("voice.wake_word", "hey nexus").lower().strip()
        t = re.sub(r"[^a-z0-9 ]", "", text.lower())
        if wake in t:
            return t.split(wake, 1)[1].strip()
        words, n = t.split(), len(wake.split())
        for i in range(len(words) - n + 1):
            if difflib.SequenceMatcher(None, " ".join(words[i:i + n]), wake).ratio() >= 0.8:
                return " ".join(words[i + n:]).strip()
        return None

    def start_wake_loop(self):
        if self._wake_thread and self._wake_thread.is_alive():
            return
        ok, why = self.stt_status()
        if not ok:
            self.bus.publish("voice.error", {"message": why})
            return
        self._stop_listen.clear()
        self._wake_thread = threading.Thread(target=self._wake_loop, daemon=True, name="nexus-wake")
        self._wake_thread.start()

    def stop_wake_loop(self):
        self._stop_listen.set()

    @property
    def wake_active(self) -> bool:
        return bool(self._wake_thread and self._wake_thread.is_alive() and not self._stop_listen.is_set())

    def _wake_loop(self):
        self.bus.publish("voice.wake", {"active": True})
        while not self._stop_listen.is_set():
            try:
                if self._busy.locked() or self.speaking:
                    time.sleep(0.3)
                    continue
                with self._busy:
                    audio = self._record_utterance(8.0, wait_speech=60.0)
                if audio is None or len(audio) < RATE * 0.4:
                    continue
                text = self.transcribe(audio, self.cfg.get("voice.wake_stt_model", "tiny.en"))
                rest = self._wake_match(text)
                if rest is None:
                    continue
                self.bus.publish("voice.wake_heard", {})
                if len(rest.split()) >= 2:
                    self.bus.publish("voice.transcript", {"text": rest, "wake": True})
                else:
                    cmd = self.listen_once()
                    if not cmd:
                        continue
            except Exception:
                log.exception("wake loop error")
                time.sleep(2)
        self.bus.publish("voice.wake", {"active": False})
