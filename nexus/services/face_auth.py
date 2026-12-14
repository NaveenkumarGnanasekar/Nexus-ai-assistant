"""Local face authentication with active liveness (random head-turn challenge).

Uses OpenCV's YuNet detector + SFace recogniser (ONNX, fully offline). Face templates are
encrypted with the OS-keyring device key. Limitation (documented): this defeats printed photos
and static screens, but a high-quality live video replay of the owner could still fool a
single RGB camera - the PIN remains the root of trust for vault encryption.
"""
from __future__ import annotations

import json
import logging
import random
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

log = logging.getLogger("nexus.face")
DETECTOR = "face_detection_yunet_2023mar.onnx"
RECOGNIZER = "face_recognition_sface_2021dec.onnx"
Frame = Callable[[object, str], None]


class FaceAuth:
    def __init__(self, data_dir: Path, cfg):
        self.dir = Path(data_dir)
        self.models = self.dir / "models"
        self.models.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self.template_path = self.dir / "face.template"
        self._cancel = threading.Event()

    # capability ----------------------------------------------------------
    def status(self) -> tuple[bool, str]:
        try:
            import cv2
        except Exception:
            return False, "OpenCV is not installed (pip install opencv-python)."
        if not hasattr(cv2, "FaceDetectorYN") or not hasattr(cv2, "FaceRecognizerSF"):
            return False, "This OpenCV build lacks FaceDetectorYN/FaceRecognizerSF (need OpenCV >= 4.8)."
        for m in (DETECTOR, RECOGNIZER):
            if not (self.models / m).exists():
                return False, f"Face model missing: {m}. Run: python -m nexus.tools.fetch_models"
        return True, "ready"

    def enrolled(self) -> bool:
        return self.template_path.exists()

    def cancel(self):
        self._cancel.set()

    # template storage ----------------------------------------------------
    def _device_key(self) -> bytes | None:
        try:
            import keyring
            from .vault import SERVICE, keyring_available
            if not keyring_available():
                return None
            k = keyring.get_password(SERVICE, "face-key")
            if not k:
                k = secrets.token_hex(32)
                keyring.set_password(SERVICE, "face-key", k)
            return bytes.fromhex(k)
        except Exception:
            return None

    def _save(self, feats: np.ndarray, key: bytes):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = secrets.token_bytes(12)
        blob = nonce + AESGCM(key).encrypt(nonce, json.dumps(feats.tolist()).encode(), b"face")
        self.template_path.write_bytes(blob)
        try:
            self.template_path.chmod(0o600)
        except OSError:
            pass

    def _load(self) -> np.ndarray | None:
        key = self._device_key()
        if key is None or not self.template_path.exists():
            return None
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            b = self.template_path.read_bytes()
            return np.array(json.loads(AESGCM(key).decrypt(b[:12], b[12:], b"face")), dtype=np.float32)
        except Exception:
            return None

    def delete_template(self):
        self.template_path.unlink(missing_ok=True)

    # camera pipeline -----------------------------------------------------
    def _open(self):
        import cv2
        cap = cv2.VideoCapture(int(self.cfg.get("vault.camera_index", 0)))
        if not cap.isOpened():
            raise RuntimeError("Camera not available (check privacy settings / permissions).")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        return cap

    def _models(self):
        import cv2
        det = cv2.FaceDetectorYN.create(str(self.models / DETECTOR), "", (320, 320), 0.85, 0.3, 5)
        rec = cv2.FaceRecognizerSF.create(str(self.models / RECOGNIZER), "")
        return det, rec

    @staticmethod
    def _detect(det, frame):
        h, w = frame.shape[:2]
        det.setInputSize((w, h))
        _, faces = det.detect(frame)
        if faces is None or len(faces) == 0:
            return None
        return max(faces, key=lambda f: f[2] * f[3])

    @staticmethod
    def _yaw(face) -> float:
        re_x, le_x, nose_x = face[4], face[6], face[8]
        eye_dist = abs(le_x - re_x) or 1.0
        return float((nose_x - (re_x + le_x) / 2.0) / eye_dist)

    def _liveness_and_features(self, cap, det, rec, on_frame: Frame, timeout=25.0):
        """Returns (ok, reason, mean_feature). Random head-turn challenge + frontal capture."""
        import cv2
        order = random.sample(["left", "right"], 2)
        stage, base, t0 = 0, [], time.time()
        feats, moved = [], 0.0
        prev_gray = None
        while time.time() - t0 < timeout and not self._cancel.is_set():
            ok, frame = cap.read()
            if not ok:
                return False, "Camera read failed", None
            face = self._detect(det, frame)
            if face is None:
                on_frame(frame, "No face found - look at the camera")
                continue
            if face[2] < 90:
                on_frame(frame, "Move closer to the camera")
                continue
            yaw = self._yaw(face)
            x, y, w, h = [int(v) for v in face[:4]]
            gray = cv2.cvtColor(frame[max(0, y):y + h, max(0, x):x + w], cv2.COLOR_BGR2GRAY)
            gray = cv2.resize(gray, (64, 64)) if gray.size else None
            if gray is not None and prev_gray is not None:
                moved += float(np.mean(cv2.absdiff(gray, prev_gray)))
            prev_gray = gray
            if stage == 0:
                base.append(yaw)
                on_frame(frame, "Hold still, looking straight at the camera...")
                if len(base) >= 8:
                    b = float(np.median(base)); stage = 1
            elif stage in (1, 2):
                want = order[stage - 1]
                delta = yaw - b
                on_frame(frame, f"Slowly turn your head to the {want.upper()} (as seen in the preview)")
                # preview is mirrored: user's 'left' moves the nose toward image right (+yaw)
                if (want == "left" and delta > 0.16) or (want == "right" and delta < -0.16):
                    stage += 1
            elif stage == 3:
                on_frame(frame, "Great - now look straight again")
                if abs(yaw - b) < 0.08:
                    stage = 4
            else:
                on_frame(frame, "Verifying...")
                try:
                    feats.append(rec.feature(rec.alignCrop(frame, face)))
                except Exception:
                    continue
                if len(feats) >= 3:
                    if moved < 1.0:
                        return False, "Liveness failed (no natural motion detected)", None
                    return True, "ok", np.mean(np.vstack(feats), axis=0, keepdims=True).astype(np.float32)
        return False, ("Cancelled" if self._cancel.is_set() else "Timed out"), None

    def verify(self, on_frame: Frame) -> tuple[bool, str]:
        self._cancel.clear()
        ok, why = self.status()
        if not ok:
            return False, why
        tmpl = self._load()
        if tmpl is None:
            return False, "No face enrolled (or the system keyring is unavailable)."
        import cv2
        cap = None
        try:
            cap = self._open()
            det, rec = self._models()
            ok, reason, feat = self._liveness_and_features(cap, det, rec, on_frame)
            if not ok:
                return False, reason
            score = float(rec.match(feat, tmpl.reshape(1, -1), cv2.FaceRecognizerSF_FR_COSINE))
            thr = float(self.cfg.get("vault.face_threshold", 0.363))
            return (score >= thr), (f"Match ({score:.2f})" if score >= thr else f"Face did not match ({score:.2f})")
        except Exception as e:
            log.exception("face verify failed")
            return False, str(e)
        finally:
            if cap:
                cap.release()

    def enroll(self, on_frame: Frame) -> tuple[bool, str]:
        self._cancel.clear()
        ok, why = self.status()
        if not ok:
            return False, why
        key = self._device_key()
        if key is None:
            return False, "Face unlock needs a system keyring (GNOME Keyring / KWallet) to protect the template."
        cap = None
        try:
            cap = self._open()
            det, rec = self._models()
            ok, reason, feat = self._liveness_and_features(cap, det, rec, on_frame)
            if not ok:
                return False, reason
            self._save(feat, key)
            return True, "Face enrolled"
        except Exception as e:
            log.exception("face enroll failed")
            return False, str(e)
        finally:
            if cap:
                cap.release()
