"""Short, randomized motion prompts for the exhibition webcam."""
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import sys

import cv2
import numpy as np


def eye_reader():
    """Optional offline blink model. Head prompts run independently of this model."""
    model = Path(__file__).parent / "models" / "face_landmarker.task"
    if not model.is_file():
        return None
    try:
        if os.getenv("LOCALAPPDATA"):
            deps = Path(os.environ["LOCALAPPDATA"]) / "SentinelGate" / "vision"
            if deps.is_dir() and str(deps) not in sys.path:
                sys.path.insert(0, str(deps))
        # MediaPipe optionally imports the full TensorFlow stack for doc generation.
        # The laptop needs only the bundled LiteRT runtime for this model.
        skip_docs = "tensorflow" not in sys.modules
        if skip_docs:
            sys.modules["tensorflow"] = None
        try:
            import mediapipe as mp
        finally:
            if skip_docs:
                del sys.modules["tensorflow"]
        vision = mp.tasks.vision
        task = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
            output_face_blendshapes=True))

        def read(frame):
            result = task.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                          data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            if result.face_blendshapes:
                scores = {s.category_name: s.score for s in result.face_blendshapes[0]}
                return min(scores["eyeBlinkLeft"], scores["eyeBlinkRight"])
            return None
        read.close = task.close
        return read
    except Exception as exc:
        print("Blink model unavailable. Using head movements.", exc)
        return None


def pose(face):
    # Express the nose in eye-width units along and across the eye line.
    # Mouth/chin landmarks may move or be hidden. Roll is for enrollment only.
    a, b, nose = np.asarray(face[4:10], dtype=float).reshape(3, 2)
    if not np.isfinite([a, b, nose]).all():
        return None
    axis = b - a
    if axis[0] < 0:
        axis = -axis
    eye = (a + b) / 2
    down = np.array([-axis[1], axis[0]])
    width_squared = axis @ axis
    if width_squared < 30**2:
        return None
    return (float((nose - eye) @ axis / width_squared),
            float((nose - eye) @ down / width_squared),
            float(np.degrees(np.arctan2(axis[1], axis[0]))))


def similar(a, b, threshold):
    if a is None or b is None:
        return False
    return float(a.ravel() @ b.ravel()) >= threshold * max(1e-8, float(np.linalg.norm(a)*np.linalg.norm(b)))


PROMPTS = {"left": "Turn slightly to your left and hold", "right": "Turn slightly to your right and hold",
           "up": "Tip your head slightly back and hold", "down": "Nod slightly down and hold",
           "blink": "Blink slowly twice"}
TRACKING_GRACE = .9


@dataclass
class Challenge:
    person: str
    reference: np.ndarray
    center: tuple
    action: str
    deadline: float
    returning: bool = False
    hits: int = 0
    blinks: int = 0
    eye_state: str = "start"
    lost_since: float | None = None
    lost_reason: str = ""

    @classmethod
    def begin(cls, person, feature, center, now, can_blink):
        choices = list(PROMPTS) if can_blink else list(PROMPTS)[:-1]
        return cls(person, feature.copy(), center, secrets.choice(choices), now + 9)

    @property
    def instruction(self):
        if self.lost_since is not None:
            return "Face the camera again"
        return "Look straight at the camera and hold" if self.returning else PROMPTS[self.action]

    @property
    def progress(self):
        if self.lost_since is not None:
            return "Tracking paused"
        if self.returning:
            return f"Verifying · {self.hits}/3"
        if self.action == "blink":
            return f"{self.blinks}/2"
        return "Hold there" if self.hits else ""

    def pause_tracking(self, now, reason):
        # Ignore uncertain frames. Never join two halves of a blink or count
        # movement samples or final identity matches across a tracking gap.
        if self.lost_since is None:
            self.lost_since, self.lost_reason = now, reason
        self.hits = 0
        self.eye_state = "start"

    def resume_tracking(self, name):
        if self.lost_since is None:
            return True
        if name != self.person:
            return False
        self.lost_since, self.lost_reason = None, ""
        return True

    def update(self, position, blink, name):
        if position is None:
            self.hits = 0
            return False
        dx, dy = (x-y for x, y in zip(position[:2], self.center[:2]))
        if self.returning:
            centered = abs(dx) < .08 and abs(dy) < .055 and name == self.person
            self.hits = self.hits + 1 if centered else 0
            return self.hits >= 3
        if self.action == "blink":
            if blink is None:
                self.eye_state = "start"
            elif blink < .28:
                if self.eye_state == "closed":
                    self.blinks += 1
                self.eye_state = "open"
            elif blink > .60 and self.eye_state == "open":
                self.eye_state = "closed"
            self.returning = self.blinks >= 2
        else:
            # In an unmirrored webcam frame, the subject's left is image right.
            moved = {"left": dx > .14, "right": dx < -.14,
                     "up": dy < -.09, "down": dy > .09}[self.action]
            self.hits = self.hits + 1 if moved else 0
            if self.hits >= 2:
                self.returning, self.hits = True, 0
        return False
