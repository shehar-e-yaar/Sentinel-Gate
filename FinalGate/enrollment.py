"""Guided enrollment for a single local admin session. No camera images are stored."""
import secrets
from statistics import median
from liveness import similar

STEPS = ("Look straight at the camera", "Turn slightly to your left",
         "Turn slightly to your right", "Tip your head slightly back", "Nod slightly down")
TILTS = ("Tilt your left ear toward your shoulder", "Tilt your right ear toward your shoulder")


class Enrollment:
    def __init__(self, name, existing, profiles, threshold):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 48 or not name.isprintable():
            raise ValueError("Enter a name of 1 to 48 characters.")
        self.name = name.strip()
        found = next((n for n, _ in profiles if n.casefold() == self.name.casefold()), None)
        if existing:
            if not found:
                raise ValueError("Select a saved profile.")
            self.name = found
        elif found:
            raise ValueError("This name already exists. Choose Add angles on its profile.")
        self.existing = existing
        self.id = secrets.token_urlsafe(16)
        self.threshold = threshold
        self.samples = []
        self.center = None
        self.tilt_from = len(STEPS)
        self.hint = "Hold each pose until the next instruction."
        self.reset_hold()

    def reset_hold(self):
        self.hold = []
        self.positions = []
        self.since = self.last = None

    def use_tilts(self, step):
        if step != len(self.samples) or step not in (3, 4) or self.tilt_from <= step:
            raise ValueError("The capture step changed. Follow the current prompt.")
        self.tilt_from = len(self.samples)
        self.reset_hold()
        self.hint = "Keep looking at the camera and tilt gently sideways."

    def status(self):
        step = len(self.samples)
        instructions = STEPS[:self.tilt_from] + TILTS[self.tilt_from-3:]
        return dict(id=self.id, name=self.name, existing=self.existing, count=step,
                    tiltFrom=self.tilt_from,
                    complete=step == len(STEPS), hint=self.hint,
                    instruction=instructions[step] if step < len(STEPS) else "All five views captured")

    def check(self, count, person, feature, position):
        if count != 1 or feature is None:
            return "One person at a time" if count > 1 else "Move into the camera view"
        if position is None:
            return "Move closer so both eyes are visible"
        if person and (not self.existing or person != self.name):
            return f"Already recognized as {person}. Check the selected profile."
        if not self.samples:
            if self.existing and person != self.name:
                return "Look straight ahead to match the saved profile"
            if abs(position[0]) > .12:
                return "Center your face and look straight ahead"
        else:
            if not similar(feature, self.samples[0], self.threshold):
                return "Keep the same face in view and turn a little less"
            dx, dy = (x-y for x,y in zip(position[:2], self.center[:2]))
            step = len(self.samples)
            if step < 3:
                if (dx if step==1 else -dx) > .085:
                    return ""
                return "Move gently in the indicated direction, keeping both eyes visible"
            if abs(dx) >= .12:
                return "Turn back toward the camera first"
            if step >= self.tilt_from:
                if len(position) < 3 or len(self.center) < 3:
                    return "Keep both eyes in view"
                roll = (position[2] - self.center[2]) * (1 if step == 3 else -1)
                if roll < 12:
                    return "Keep looking forward and tilt your head sideways"
            else:
                motion = -dy if step == 3 else dy
                if motion < .055:
                    if motion < -.035:
                        return "Move in the opposite direction"
                    return "Move your head gently, keeping your eyes on the camera"
        return ""

    def observe(self, count, person, feature, position, now):
        if len(self.samples) == len(STEPS):
            return
        problem = self.check(count, person, feature, position)
        if problem:
            self.reset_hold()
            self.hint = problem
            return
        if self.hold and (now-self.last > .8 or not similar(feature, self.hold[0], self.threshold)):
            self.reset_hold()
        if not self.hold:
            self.since = now
        self.hold.append(feature.copy())
        self.positions.append(position)
        self.last = now
        self.hint = "Hold still…"
        if len(self.hold) >= 3 and now-self.since >= .28:
            if not self.samples:
                self.center = tuple(median(values) for values in zip(*self.positions))
            self.samples.append(self.hold[-1])
            self.reset_hold()
            self.hint = ("Review the name and confirm access below." if len(self.samples) == len(STEPS)
                         else "Follow the next prompt and hold still.")
