"""Drive one FinalGate Uno and share one camera between face and QR scanning."""
from queue import Queue
from threading import Event, RLock, Thread
import time
import traceback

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
    def __init__(self, args, store, identify, profiles):
        self.args, self.store, self.identify, self.profiles = args, store, identify, profiles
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
        self.reset_scan()
        self.workers = [Thread(target=self.run_board, daemon=True),
                        Thread(target=self.run_camera, daemon=True)]
        for worker in self.workers:
            worker.start()

    def close(self):
        self.stop.set()
        self.speech.messages.put(None)
        for worker in self.workers:
            worker.join(timeout=2)

    def reset_scan(self):
        self.armed = True
        self.previous = None
        self.streak = 0
        self.empty_since = None
        self.unknown_since = None
        self.reported = False
        self.hint = ""

    def view(self, mode):
        with self.lock:
            self.last_view = time.monotonic()
            if mode != self.mode:
                self.mode = mode
                self.revision += 1
                self.reset_scan()
                self.frame = None

    def state(self):
        with self.lock:
            now = time.monotonic()
            elapsed = now - self.changed
            phase = self.phase
            if phase == "Granted" and elapsed >= 1:
                phase = "Opening"
            if phase == "Open" and elapsed >= 6:
                phase = "Closing"
            return dict(port=self.port, link=self.link, phase=phase, profiles=self.profiles,
                        remaining=max(0, 6 - elapsed) if phase == "Open" else 0,
                        keypad=max(0, self.lock_until - now), voice=self.speech.enabled,
                        voiceAvailable=self.speech.available, camera=self.camera_status,
                        hint=self.banner if now < self.banner_until else self.hint)

    def notice(self, text, seconds=3):
        self.banner = text
        self.banner_until = time.monotonic() + seconds

    def transition(self, phase):
        self.phase = phase
        self.changed = time.monotonic()
        self.streak = 0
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
        self.pending = (person, method)
        self.transition("Sending")
        try:
            if self.board.write(b"OPEN\n") != 5:
                raise serial.SerialException("Incomplete OPEN command")
        except (serial.SerialException, OSError):
            self.unconfirmed()
            self.board.close()

    def scan_face(self, count, person, now):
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
            self.streak = 0
            if self.phase in ("Offline", "Starting", "Unknown"):
                preview = person or ("Unknown face" if count == 1 else "Camera preview")
                self.hint = preview + " · Gate unavailable"
            else:
                self.hint = "Waiting for the gate"
            return
        if count != 1 or not person:
            self.streak = 0
            self.previous = None
            if count == 1:
                self.hint = "Face not recognized"
                self.unknown_since = self.unknown_since or now
                if now - self.unknown_since > 1.2 and not self.reported:
                    self.denied("Unknown", "Face", "Face not recognized")
                    self.reported = True
            else:
                self.unknown_since = None
                self.hint = "One person at a time" if count else "Look at the camera"
            return
        self.unknown_since = None
        self.streak = self.streak + 1 if person == self.previous else 1
        self.previous = person
        self.hint = "Checking " + person
        if self.streak >= 5:
            self.armed = False
            self.request(person, "Face")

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
                    ok, frame = capture.read()
                    if not ok:
                        raise RuntimeError("Camera unavailable")
                    if mode == "face":
                        count, person = self.identify(frame)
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
                        if mode == "face":
                            self.scan_face(count, person, now)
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
