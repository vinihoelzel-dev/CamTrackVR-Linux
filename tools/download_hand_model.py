"""Download the Hand Landmarker model used by PC-side hand tracking."""
from pathlib import Path
import urllib.request

URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
target = Path(__file__).resolve().parent.parent / "models" / "hand_landmarker.task"
target.parent.mkdir(parents=True, exist_ok=True)
if target.exists():
    print(target)
else:
    print("Downloading hand_landmarker.task ...")
    urllib.request.urlretrieve(URL, target)
    print(target)
