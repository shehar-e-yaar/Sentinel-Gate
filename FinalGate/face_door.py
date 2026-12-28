"""Enroll authorized people by name, then operate the tabletop servo door."""
import argparse
from contextlib import closing, ExitStack
from io import BytesIO
from pathlib import Path
import sqlite3

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
PROFILE = ROOT / "authorized.npy"
ORIGINAL_NAME = ROOT / "original_name.txt"
DATABASE = ROOT / "authorized.sqlite3"
MATCH_THRESHOLD = 0.50  # Starting value for this demo; test in your lighting.
SAMPLES = 3


def load_profiles():
    profiles = []
    if PROFILE.exists():
        label = ORIGINAL_NAME.read_text(encoding="utf-8-sig").strip() if ORIGINAL_NAME.exists() else ""
        profiles.append((label or "Original user", np.load(PROFILE, allow_pickle=False)))
    if DATABASE.exists():
        with closing(sqlite3.connect(DATABASE)) as db:
            for name, data in db.execute("SELECT name, samples FROM people ORDER BY id"):
                profiles.append((name, np.load(BytesIO(data), allow_pickle=False)))
    return profiles


def save_person(name, samples):
    data = BytesIO()
    np.save(data, np.stack(samples), allow_pickle=False)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS people "
                   "(id TEXT PRIMARY KEY, name TEXT NOT NULL, samples BLOB NOT NULL)")
        try:
            db.execute("INSERT INTO people VALUES (?, ?, ?)",
                       (name.casefold(), name, data.getvalue()))
        except sqlite3.IntegrityError:
            raise SystemExit(f"{name} is already enrolled. Use a distinct name.")


def match_person(recognizer, feature, profiles):
    best_score = float("-inf")
    best_person = None
    for person, samples in profiles:
        score = max(recognizer.match(feature, ref, cv2.FaceRecognizerSF_FR_COSINE)
                    for ref in samples)
        if score >= MATCH_THRESHOLD and score > best_score:
            best_score = score
            best_person = person
    return best_person


def models():
    detector = cv2.FaceDetectorYN.create(
        str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (320, 320)
    )
    recognizer = cv2.FaceRecognizerSF.create(
        str(MODELS / "face_recognition_sface_2021dec.onnx"), ""
    )
    return detector, recognizer


def detect(frame, detector, recognizer):
    detector.setInputSize((frame.shape[1], frame.shape[0]))
    _, faces = detector.detect(frame)
    count = 0 if faces is None else len(faces)
    if count != 1:
        return count, None
    return count, recognizer.feature(recognizer.alignCrop(frame, faces[0]))


def enroll(args):
    name = (args.name if args.name is not None else input("Person's name: ")).strip()
    if not name:
        raise SystemExit("Enter a name for this person.")
    if any(person.casefold() == name.casefold() for person, _ in load_profiles()):
        raise SystemExit(f"{name} is already enrolled. Use a distinct name.")
    captures = []
    detector, recognizer = models()
    with ExitStack() as resources:
        camera = cv2.VideoCapture(args.camera)
        resources.callback(camera.release)
        resources.callback(cv2.destroyAllWindows)
        if not camera.isOpened():
            raise SystemExit("Camera unavailable. Close other camera apps or try --camera 1.")
        while True:
            ok, frame = camera.read()
            if not ok:
                raise SystemExit("The camera stopped sending frames.")
            _, feature = detect(frame, detector, recognizer)
            status = "Show exactly one face"
            if feature is not None:
                status = f"{name}: SPACE to save view {len(captures) + 1}/{SAMPLES}"
            cv2.putText(frame, status, (10, 32), cv2.FONT_HERSHEY_SIMPLEX,
                        0.7, (0, 255, 255), 2)
            cv2.imshow("Face door - Q to quit", frame)
            key = cv2.waitKey(1) & 0xff
            if key in (ord("q"), 27):
                return
            if key == ord(" ") and feature is not None:
                captures.append(feature.copy())
                if len(captures) == SAMPLES:
                    save_person(name, captures)
                    print(f"Saved {name}. Run enroll again to add another person.")
                    return


def start_gate(args, store):
    from gate_service import Gate
    profiles = load_profiles()
    detector, recognizer = models()

    def identify(frame):
        count, feature = detect(frame, detector, recognizer)
        person = match_person(recognizer, feature, profiles) if feature is not None else None
        return count, person

    return Gate(args, store, identify, len(profiles))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["enroll", "run"])
    parser.add_argument("--name", help="Person to enroll (prompts if omitted)")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--background", action="store_true", help="Wait for admin login without opening a tab")
    parser.add_argument("--port", help="Optional port, e.g. COM9. Default: detect one connected Uno.")
    args = parser.parse_args()
    if args.mode == "enroll":
        enroll(args)
    else:
        from dashboard import launch
        launch(ROOT, args, start_gate)
