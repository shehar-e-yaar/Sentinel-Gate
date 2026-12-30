"""Fetch the OpenCV models and optional MediaPipe model, verifying pinned digests."""
import argparse
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

BASE = "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/"
FILES = {
    "face_detection_yunet/face_detection_yunet_2023mar.onnx":
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    "face_recognition_sface/face_recognition_sface_2021dec.onnx":
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blink", action="store_true", help="Also install the optional MediaPipe face landmarker")
    if parser.parse_args().blink:
        FILES["https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"] = (
            "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff")
    folder = Path(__file__).resolve().parent / "models"
    folder.mkdir(exist_ok=True)
    for source, expected in FILES.items():
        target = folder / Path(source).name
        if target.exists() and sha256(target.read_bytes()).hexdigest() == expected:
            print("Already installed", target.name)
            continue
        print("Downloading", target.name)
        with urlopen(source if source.startswith("https://") else BASE + source, timeout=90) as response:
            data = response.read()
        if sha256(data).hexdigest() != expected:
            raise SystemExit("Unexpected download. Check the OpenCV Zoo source and retry.")
        target.write_bytes(data)
