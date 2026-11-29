"""Download the Lite Pose Landmarker model."""
from pathlib import Path
import urllib.request

URL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
target = Path(__file__).resolve().parent.parent / "models" / "pose_landmarker_lite.task"
target.parent.mkdir(parents=True, exist_ok=True)
if target.exists():
    print(target)
else:
    print("Downloading pose_landmarker_lite.task ...")
    urllib.request.urlretrieve(URL, target)
    print(target)
