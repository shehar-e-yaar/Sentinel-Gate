"""Drive one FinalGate Uno and share one camera between face and QR scanning."""
from queue import Queue
from threading import Event, RLock, Thread
import time
import traceback
import base64
import secrets
from liveness import Challenge, TRACKING_GRACE, eye_reader, similar
from enrollment import Enrollment

import cv2
import serial
from serial.tools import list_ports


class Speech:
    def __init__(self):
        self.messages = Queue()
        self.enabled = True
        self.available = True
        Thread(target=self._worker, daemon=True).start()

    def say(self, message):
        if self.available and self.enabled:
            self.messages.put(message)

    def _worker(self):
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                while True:
                    message = self.messages.get()
                    if message is None:
                        voice.Speak("", 3)
                        return
                    # Async, replace stale announcements and read names as plain text.
                    voice.Speak(message if self.enabled else "", 1 | 2 | 16)
            finally:
                pythoncom.CoUninitialize()
        except Exception as error:
            self.available = False
            print("Windows speech unavailable:", error)


class Gate:
    def __init__(self, args, store, identify, profiles, save_capture=None, threshold=.50, remove_capture=None):
        self.args, self.store, self.identify, self.profiles = args, store, identify, profiles
        self.save_capture, self.threshold = save_capture, threshold
        self.remove_capture = remove_capture
        self.roster_version = secrets.token_urlsafe(16)
        self.draft = None
        self.lock = RLock()
        self.stop = Event()
        self.speech = Speech()
        self.mode = "pause"
        self.last_view = time.monotonic()
        self.frame = None
        self.camera_status = "Starting camera"
        self.port = ""
        self.link = "Looking for Arduino"
        self.phase = "Offline"
        self.changed = 0
        self.lock_until = 0
        self.board = None
        self.pending = None
        self.hint = ""
        self.banner = ""
        self.banner_until = 0
        self.revision = 0
        self.read_eyes = None
        self.loading_eyes = True
        self.visitor = self.challenge = None
        self.last_face_frame = 0
        self.reset_scan()
        self.workers = [Thread(target=self.run_board, daemon=True),
                        Thread(target=self.load_eyes, daemon=True),
                        Thread(target=self.run_camera, daemon=True)]
        for worker in self.workers:
            worker.start()

    def load_eyes(self):
        # Optional blink model initialization must not delay the admin page.
        reader = eye_reader()
        with self.lock:
            self.loading_eyes = False
            if not self.stop.is_set():
                self.read_eyes = reader
                return
        if reader:
            reader.close()

    def close(self):
        self.stop.set()
        with self.lock:
            self.draft = None
            self.reset_scan()
            self.frame = None
        self.speech.messages.put(None)
        for worker in (self.workers[0], self.workers[-1]):
            worker.join(timeout=2)
        if self.read_eyes and not self.workers[-1].is_alive():
            self.read_eyes.close()

    def reset_scan(self):
        self.cancel_checks("Scan ended")
        self.centers = []
        self.candidate = None
        self.armed = True
        self.previous = None
        self.empty_since = None
        self.unknown_since = None
        self.hint = ""

    def view(self, mode):
        with self.lock:
            self.expire_checks(time.monotonic())
            self.last_view = time.monotonic()
            if mode != self.mode:
                if mode == "enroll" and self.challenge:
                    self.store.event(self.challenge.person, "Liveness", "Cancelled", "Switched to face enrollment")
                    self.challenge = None
                self.draft = None
                self.mode = mode
                self.revision += 1
                self.reset_scan()
                self.frame = None

    def people(self):
        with self.lock:
            return [dict(name=n, samples=len(s)) for n,s in self.profiles]

    def enroll(self, action, data):
        with self.lock:
            if self.mode != "enroll" or self.stop.is_set():
                raise ValueError("Open Faces to start a new capture.")
            if action == "remove":
                if self.draft:
                    raise ValueError("Finish or discard the current capture first.")
                name = data.get("name")
                matches = [s for n, s in self.profiles if n == name]
                if len(matches) != 1 or data.get("version") != self.roster_version:
                    raise ValueError("The list changed. Select the profile again.")
                self.profiles = self.remove_capture(name, matches[0])
                self.roster_version = secrets.token_urlsafe(16)
                self.reset_scan()
            elif action == "begin":
                self.draft = Enrollment(data.get("name"), data.get("existing") is True,
                                        self.profiles, self.threshold)
            elif not self.draft or data.get("id") != self.draft.id:
                raise ValueError("Capture ended. Please start again.")
            elif action == "tilts":
                self.draft.use_tilts(data.get("step"))
                self.speech.say(self.draft.status()["instruction"])
            elif action == "save":
                if not self.draft.status()["complete"]:
                    raise ValueError("Capture all five views first.")
                self.profiles = self.save_capture(self.draft)
                self.roster_version = secrets.token_urlsafe(16)
                self.draft = None
            elif action == "cancel":
                self.draft = None
            else:
                raise ValueError("Unknown capture action.")
            self.revision += 1
            return self.enrollment_state()

    def enrollment_state(self):
        return dict(people=self.people(), version=self.roster_version,
                    draft=self.draft.status() if self.draft else None)

    def state(self):
        with self.lock:
            now = time.monotonic()
            self.expire_checks(now)
            elapsed = now - self.changed
            phase = self.phase
            if phase == "Granted" and elapsed >= 1:
                phase = "Opening"
            if phase == "Open" and elapsed >= 6:
                phase = "Closing"
            return dict(port=self.port, link=self.link, phase=phase, profiles=len(self.profiles),
                        enrollment=self.enrollment_state() if self.mode=="enroll" else None,
                        remaining=max(0, 6 - elapsed) if phase == "Open" else 0,
                        keypad=max(0, self.lock_until - now), voice=self.speech.enabled,
                        voiceAvailable=self.speech.available, camera=self.camera_status,
                        blink=bool(self.read_eyes), blinkLoading=self.loading_eyes,
                        visitor=self.public_visitor(now),
                        challenge=self.prompt(now),
                        hint=self.banner if now < self.banner_until else self.hint)

    def notice(self, text, seconds=3):
        self.banner = text
        self.banner_until = time.monotonic() + seconds

    def transition(self, phase):
        self.cancel_checks("Gate state changed")
        self.phase = phase
        self.changed = time.monotonic()
        self.candidate = None
        self.centers = []
        self.unknown_since = None

    def denied(self, person, method, reason):
        self.store.event(person, method, "Denied", reason)
        self.notice(reason)
        self.speech.say("Access denied. " + reason)

    def unconfirmed(self):
        if self.pending:
            person, method = self.pending
            self.pending = None
            self.store.event(person, method, "Unconfirmed", "No Arduino acknowledgement")
            self.notice("No confirmation from the gate", 5)

    def receive(self, line):
        if line.startswith("Ready."):
            self.unconfirmed()
            self.lock_until = 0
            self.transition("Closed")
            self.link = "Connected"
        elif line.startswith("Access granted."):
            person, method = self.pending or ("Keypad user", "PIN")
            self.pending = None
            self.transition("Granted")
            self.store.event(person, method, "Granted", "Arduino accepted entry")
            named = method != "PIN" and person != "Original user"
            self.notice("Welcome, " + person if named else "Access granted", 4)
            self.speech.say(f"Welcome, {person}. Access granted." if named else "Access granted.")
        elif line == "OPENED":
            self.transition("Open")
        elif line == "CLOSED":
            self.transition("Closed")
            self.notice("Gate closed", 1.3)
        elif line == "Wrong PIN":
            self.denied("Keypad user", "PIN", "Incorrect PIN")
        elif line.startswith("Keypad locked"):
            self.lock_until = time.monotonic() + 30
            self.notice("Keypad locked for 30 seconds")
            self.speech.say("Keypad locked for thirty seconds.")
        elif line == "Keypad ready":
            self.lock_until = 0

    def find_port(self):
        if self.args.port:
            return self.args.port
        ports = [p.device for p in list_ports.comports()
                 if "CH340" in p.description.upper() or "ARDUINO UNO" in p.description.upper()
                 or (p.vid, p.pid) in {(0x1A86, 0x7523), (0x2341, 0x0043), (0x2341, 0x0001)}]
        if len(ports) != 1:
            self.link = "Choose --port for your Uno" if ports else "Connect the Uno by USB"
            return None
        return ports[0]

    def run_board(self):
        while not self.stop.is_set():
            try:
                port = self.find_port()
                if port:
                    self.listen(port)
            except (serial.SerialException, OSError) as error:
                self.link = "Port busy or disconnected"
                print("Arduino:", error, flush=True)
            except Exception:
                traceback.print_exc()
                self.link = "Check Arduino connection"
            finally:
                with self.lock:
                    self.board = None
                    self.port = ""
                    self.unconfirmed()
                    self.transition("Offline")
            self.stop.wait(2.5)

    def listen(self, port):
        self.link = "Connecting to " + port
        with serial.Serial(port, 9600, timeout=0, write_timeout=0.5) as board:
            with self.lock:
                self.board = board
                self.port = port
                self.transition("Starting")
            buffer = bytearray()
            warned = False
            while not self.stop.wait(0.025):
                with self.lock:
                    buffer.extend(board.read(512))
                    while b"\n" in buffer:
                        line, _, buffer = buffer.partition(b"\n")
                        self.receive(line.decode("ascii", "replace").strip())
                    if len(buffer) > 1024:
                        buffer.clear()
                    age = time.monotonic() - self.changed
                    if self.phase == "Starting" and age > 5:
                        self.link = "Press RESET on the Uno"
                    if self.phase == "Sending" and age > 3:
                        self.unconfirmed()
                        self.transition("Unknown")
                        self.link = "Press RESET on the Uno"
                    if self.phase in ("Granted", "Open") and age > 12:
                        self.transition("Unknown")
                        self.link = "Press RESET on the Uno"
                    if self.phase != "Open":
                        warned = False
                    elif age >= 4.5 and not warned:
                        warned = True
                        self.speech.say("Gate closing.")

    def request(self, person, method):
        if self.phase != "Closed" or self.stop.is_set() or self.board is None:
            return
        self.pending = (person, method)
        self.transition("Sending")
        try:
            if self.board.write(b"OPEN\n") != 5:
                raise serial.SerialException("Incomplete OPEN command")
        except (serial.SerialException, OSError):
            self.unconfirmed()
            self.board.close()

    def prompt(self, now):
        c = self.challenge
        if c:
            return dict(person=c.person, text=c.instruction, seconds=max(0, c.deadline-now),
                        progress=c.progress)

    def cancel_checks(self, reason):
        visitor, challenge = self.visitor, self.challenge
        self.visitor = self.challenge = None
        if visitor or challenge:
            self.armed = False
            self.denied(challenge.person if challenge else "Unknown",
                        "Liveness" if challenge else "Visitor", reason)

    def expire_checks(self, now):
        if not (self.visitor or self.challenge):
            return
        if self.mode != "face" or now - self.last_view > 3:
            self.cancel_checks("Live gate view paused")
        elif now - self.last_face_frame > 1.5:
            self.cancel_checks("Camera frames stopped arriving")
        elif self.visitor and now >= self.visitor["until"]:
            self.cancel_checks("Visitor approval expired")
        elif self.challenge and now >= self.challenge.deadline:
            self.cancel_checks("Liveness check timed out")
        elif (self.challenge and self.challenge.lost_since is not None and
              now - self.challenge.lost_since >= TRACKING_GRACE):
            self.cancel_checks(self.challenge.lost_reason)

    def public_visitor(self, now):
        v = self.visitor
        if v:
            return dict(id=v["id"], seconds=max(0, v["until"] - now), image=v["image"],
                        approved=v["approved"], stamp=v["stamp"])

    def review(self, decision=None, visitor_id=None, source="Laptop"):
        with self.lock:
            now = time.monotonic()
            self.expire_checks(now)
            v = self.visitor
            if decision is not None:
                if (not v or visitor_id != v["id"] or v["approved"] or self.stop.is_set()
                        or self.phase != "Closed" or decision not in ("approve", "deny")):
                    raise ValueError("This request is no longer available.")
                if decision == "deny":
                    self.cancel_checks(source + " declined entry")
                else:
                    # Only the camera worker may consume approval, on a fresh matching frame.
                    v["approved"] = source
                    v["decision_at"] = now
            return dict(visitor=self.public_visitor(now), phase=self.phase)

    def scan_face(self, count, person, now, feature, position, blink, jpeg, captured=None):
        self.expire_checks(now)
        if captured is not None and now - captured > 1.5:
            self.cancel_checks("Camera frame delayed")
            self.centers = []
            self.candidate = None
            return
        self.last_face_frame = now
        if count == 0:
            self.empty_since = self.empty_since or now
            if now - self.empty_since >= 1:
                self.reset_scan()
        else:
            self.empty_since = None
        if not self.armed:
            self.hint = "Step away for one second to reset"
            return
        if self.phase != "Closed":
            self.hint = "Waiting for the gate" if self.phase in ("Granted", "Open", "Sending") else "Gate unavailable"
            return

        v, c = self.visitor, self.challenge
        if v:
            if count != 1 or person or not similar(feature, v["ref"], .48):
                self.cancel_checks("Visitor left or changed")
            elif v["approved"] and captured is not None and captured > v["decision_at"]:
                self.visitor = None
                self.armed = False
                self.request("Visitor", v["approved"] + " approval")
            return
        if c:
            if count > 1:
                self.cancel_checks("Multiple faces in view")
                return
            if person and person != c.person:
                self.cancel_checks("Face identity changed")
                return
            if count != 1 or position is None:
                c.pause_tracking(now, "Face lost during live check")
                return
            if not similar(feature, c.reference, .29):
                c.pause_tracking(now, "Could not confirm the same face")
                return
            if not c.resume_tracking(person):
                return
            was_returning = c.returning
            if c.update(position, blink, person):
                self.challenge = None
                self.armed = False
                self.request(person, "Face + liveness")
            elif not was_returning and c.returning:
                self.speech.say(c.instruction)
            return

        if count != 1 or not person:
            self.previous, self.centers = None, []
            if count == 1 and feature is not None and position is not None and jpeg:
                self.hint = "Checking visitor"
                if not similar(feature, self.candidate, .48):
                    self.unknown_since, self.candidate = now, feature.copy()
                elif now - self.unknown_since >= 1.2:
                    self.visitor = dict(id=secrets.token_urlsafe(18), until=now+30,
                                        image="data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
                                        ref=feature.copy(), stamp=time.time(), approved=False)
                    self.hint = "Waiting for administrator approval"
                    self.banner_until = 0
                    self.speech.say("Unknown visitor. Waiting for administrator approval.")
            else:
                self.candidate = self.unknown_since = None
                self.hint = ("One person at a time" if count > 1 else
                             "Face the camera and move closer" if count else "Look at the camera")
            return
        self.candidate = self.unknown_since = None
        if position is None or abs(position[0]) > .17:
            self.hint = "Look straight at the camera"
            self.centers = []
            return
        if self.previous != person:
            self.centers = []
        self.previous = person
        self.centers.append(position)
        self.hint = "Checking " + person
        if len(self.centers) >= 5:
            center = tuple(sum(axis)/len(axis) for axis in zip(*self.centers))
            self.challenge = Challenge.begin(person, feature, center, now, bool(self.read_eyes))
            self.centers = []
            self.banner_until = 0
            self.speech.say(self.challenge.instruction)

    def scan_qr(self, code, now):
        if not code:
            self.empty_since = self.empty_since or now
            if now - self.empty_since >= 1:
                self.previous = None
            self.hint = "Hold the visitor QR code in the frame"
            return
        self.empty_since = None
        if code == self.previous:
            self.hint = "Remove the pass before scanning again"
            return
        if self.phase != "Closed":
            self.hint = "Gate unavailable · Pass not used"
            return
        self.previous = code
        person, reason = self.store.redeem(code)
        if reason:
            self.denied(person, "QR", reason)
        else:
            self.request(person, "QR")

    def run_camera(self):
        while not self.stop.is_set():
            capture = None
            try:
                qr = cv2.QRCodeDetector()
                while not self.stop.is_set():
                    with self.lock:
                        mode, rev = self.mode, self.revision
                        if time.monotonic() - self.last_view > 3:
                            mode = "pause"
                    if mode == "pause":
                        if capture is not None:
                            capture.release()
                            capture = None
                        self.frame = None
                        self.camera_status = "Paused"
                        self.stop.wait(0.12)
                        continue
                    if capture is None:
                        self.camera_status = "Starting camera"
                        capture = cv2.VideoCapture(self.args.camera)
                        with self.lock:
                            self.reset_scan()
                    captured = time.monotonic()
                    ok, frame = capture.read()
                    if not ok:
                        raise RuntimeError("Camera unavailable")
                    if mode in ("face", "enroll"):
                        count, person, feature, position = self.identify(frame)
                        current = self.challenge
                        blink = None
                        if current and current.action == "blink" and self.read_eyes:
                            try:
                                blink = self.read_eyes(frame)
                            except Exception:
                                self.read_eyes.close()
                                self.read_eyes = None
                                with self.lock:
                                    self.cancel_checks("Eye tracking unavailable")
                    else:
                        try:
                            code = qr.detectAndDecode(frame)[0]
                        except (cv2.error, UnicodeError):
                            code = ""
                    ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    with self.lock:
                        now = time.monotonic()
                        if rev != self.revision or now - self.last_view > 3 or self.stop.is_set():
                            continue
                        self.camera_status = "Live"
                        if ok:
                            self.frame = jpeg.tobytes()
                        if mode == "enroll":
                            if self.draft and ok and now - captured < 1.5:
                                step = len(self.draft.samples)
                                self.draft.observe(count, person, feature, position, now)
                                if step != len(self.draft.samples):
                                    self.speech.say(self.draft.status()["instruction"])
                        elif mode == "face":
                            self.scan_face(count, person, now, feature, position, blink,
                                           jpeg.tobytes() if ok else None, captured)
                        else:
                            self.scan_qr(code, now)
            except Exception as error:
                self.camera_status = "Camera or scanner unavailable"
                self.frame = None
                with self.lock:
                    self.reset_scan()
                    self.hint = "Check the webcam · Retrying"
                print("Camera:", error, flush=True)
                self.stop.wait(2)
            finally:
                if capture is not None:
                    capture.release()
