"""Download the small ONNX face models (run once while online)."""
import sys
import urllib.request

from ..core.config import data_dir

BASE = "https://github.com/opencv/opencv_zoo/raw/main/models/"
FILES = {"face_detection_yunet_2023mar.onnx": BASE + "face_detection_yunet/face_detection_yunet_2023mar.onnx",
         "face_recognition_sface_2021dec.onnx": BASE + "face_recognition_sface/face_recognition_sface_2021dec.onnx"}


def main() -> int:
    dest = data_dir() / "models"
    dest.mkdir(parents=True, exist_ok=True)
    rc = 0
    for name, url in FILES.items():
        target = dest / name
        if target.exists() and target.stat().st_size > 10000:
            print("have", name)
            continue
        try:
            print("downloading", name)
            urllib.request.urlretrieve(url, target)
        except Exception as e:
            print("FAILED", name, e)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
