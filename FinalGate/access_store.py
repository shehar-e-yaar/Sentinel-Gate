"""Local exhibition data. Face samples remain in the original enrollment files."""
import base64
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import hmac
import secrets
import sqlite3
import time

import cv2


def qr_image(payload):
    pixels = cv2.QRCodeEncoder.create().encode(payload)
    pixels = cv2.copyMakeBorder(pixels, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    pixels = cv2.resize(pixels, None, fx=14, fy=14, interpolation=cv2.INTER_NEAREST)
    ok, png = cv2.imencode(".png", pixels)
    if not ok:
        raise ValueError("Could not create the QR image.")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def digest(payload):
    return hashlib.sha256(payload.encode()).hexdigest()


def pass_status(row, now):
    if row["state"] != "Active":
        return row["state"]
    if now >= row["ends"]:
        return "Expired"
    return "Scheduled" if now < row["starts"] else "Active"


class Store:
    def __init__(self, path):
        self.path = path
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, stamp REAL, person TEXT, method TEXT,
                    result TEXT, reason TEXT);
                CREATE INDEX IF NOT EXISTS events_time ON events(stamp);
                CREATE TABLE IF NOT EXISTS passes (
                    id INTEGER PRIMARY KEY, visitor TEXT, host TEXT, purpose TEXT,
                    starts REAL, ends REAL, token_hash TEXT UNIQUE, state TEXT);
                CREATE TABLE IF NOT EXISTS operator (
                    id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB, verifier BLOB);
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def event(self, person, method, result, reason):
        with self.db() as db:
            db.execute("INSERT INTO events(stamp, person, method, result, reason) VALUES(?,?,?,?,?)",
                       (time.time(), person, method, result, reason))

    def today(self):
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self.db() as db:
            return dict(db.execute("SELECT result, count(*) FROM events WHERE stamp>=? GROUP BY result",
                                   (start,)).fetchall())

    def history(self, before=0, limit=50):
        with self.db() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM events WHERE (?=0 OR id<?) ORDER BY id DESC LIMIT ?",
                (before, before, limit))]

    def passes(self):
        with self.db() as db:
            rows = db.execute("SELECT id,visitor,host,purpose,starts,ends,state FROM passes "
                              "ORDER BY id DESC").fetchall()
            configured = bool(db.execute("SELECT 1 FROM operator").fetchone())
        now = time.time()
        return dict(configured=configured, passes=[dict(r, state=pass_status(r, now)) for r in rows])

    @staticmethod
    def authorize(db, password, setup=False):
        row = db.execute("SELECT salt, verifier FROM operator WHERE id=1").fetchone()
        if not row and not setup:
            raise ValueError("Set an operator password when creating your first pass.")
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            raise ValueError("Use an operator password of 8 to 128 characters.")
        salt = row["salt"] if row else secrets.token_bytes(16)
        key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
        if row:
            if not hmac.compare_digest(row["verifier"], key):
                raise ValueError("Incorrect operator password.")
        else:
            db.execute("INSERT INTO operator VALUES(1,?,?)", (salt, key))

    def issue(self, data):
        visitor, host, purpose = [str(data.get(k, "")).strip() for k in ("visitor", "host", "purpose")]
        if not visitor or len(visitor) > 48 or len(host) > 48 or len(purpose) > 96:
            raise ValueError("Check the visitor name, host and purpose.")
        starts, ends = float(data["starts"]), float(data["ends"])
        if not 0 < starts < ends < 253402300799 or ends <= time.time():
            raise ValueError("Choose an end time after the start and after now.")
        payload = "SG1-" + secrets.token_hex(16).upper()
        image = qr_image(payload)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.authorize(db, data.get("password"), setup=True)
            cursor = db.execute("""INSERT INTO passes(visitor,host,purpose,starts,ends,token_hash,state)
                                   VALUES(?,?,?,?,?,?,'Active')""",
                                (visitor, host, purpose, starts, ends, digest(payload)))
            return dict(id=cursor.lastrowid, image=image, visitor=visitor, ends=ends, starts=starts)

    def revoke(self, data):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.authorize(db, data.get("password"))
            if not db.execute("UPDATE passes SET state='Revoked' WHERE id=? AND state='Active' AND ends>?",
                              (int(data["id"]), time.time())).rowcount:
                raise ValueError("This pass is no longer active.")

    def redeem(self, payload):
        # Commit the single use before writing OPEN. Never retry an uncertain command.
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM passes WHERE token_hash=?", (digest(payload),)).fetchone()
            if not row:
                return "Visitor", "Invalid pass"
            status = pass_status(row, time.time())
            if status != "Active":
                return row["visitor"], {"Scheduled": "Visit has not started", "Used": "Pass already used",
                                        "Revoked": "Pass revoked", "Expired": "Pass expired"}[status]
            db.execute("UPDATE passes SET state='Used' WHERE id=?", (row["id"],))
            return row["visitor"], None
