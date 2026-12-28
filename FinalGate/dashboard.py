"""Loopback-only admin login. The camera and Uno are acquired after sign-in."""
from collections import deque
import logging
import secrets
from threading import RLock
import time
import webbrowser
from urllib.request import urlopen

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.serving import make_server

from access_store import Store

HOST = "127.0.0.1"
PORT = 48731
ORIGIN = f"http://{HOST}:{PORT}"


def create_app(root, args, start_gate):
    store = Store(root / "gate_activity.sqlite3")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 8192
    lock = RLock()
    failures = deque()
    gate = key = leaving = None
    expires = 0

    def sign_out():
        nonlocal gate, key, leaving
        with lock:
            old, gate, key, leaving = gate, None, None, None
            if old:
                old.close()

    def expire():
        with lock:
            now = time.monotonic()
            if gate and (now >= expires or now - gate.last_view > 90 or
                         (leaving is not None and now - leaving > 5)):
                sign_out()

    @app.before_request
    def local_only():
        if request.host != f"{HOST}:{PORT}":
            abort(403)
        if request.method == "POST" and request.headers.get("Origin") != ORIGIN:
            abort(403)

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'")
        return response

    @app.get("/")
    def login():
        return send_from_directory(root / "web", "login.html")

    @app.get("/console")
    def console():
        # Only the empty dashboard shell is static. All private data requires the tab key.
        return send_from_directory(root / "web", "index.html")

    @app.get("/<name>")
    def asset(name):
        if name not in ("gate.css", "gate.js", "login.css", "login.js", "entrance.svg"):
            abort(404)
        return send_from_directory(root / "web", name)

    @app.get("/status")
    def status():
        with store.db() as db:
            configured = bool(db.execute("SELECT 1 FROM operator").fetchone())
        return jsonify(service="sentinel-local", configured=configured)

    @app.post("/signin")
    def signin():
        nonlocal gate, key, expires
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or request.headers.get("X-Sentinel") != "login":
            abort(400)
        with lock:
            now = time.monotonic()
            while failures and now - failures[0] >= 60:
                failures.popleft()
            if len(failures) >= 5:
                return jsonify(error="Too many attempts. Wait one minute and try again."), 429
            try:
                if data.get("username") != "admin":
                    raise ValueError
                with store.db() as db:
                    db.execute("BEGIN IMMEDIATE")
                    first = not db.execute("SELECT 1 FROM operator").fetchone()
                    if first and data.get("confirm") != data.get("password"):
                        return jsonify(error="Confirm your new password."), 400
                    store.authorize(db, data.get("password"), setup=first)
            except ValueError:
                failures.append(now)
                return jsonify(error="Check your admin username and password."), 401
            failures.clear()
            sign_out()
            try:
                gate = start_gate(args, store)
            except Exception:
                app.logger.exception("Could not start recognition")
                return jsonify(error="Could not load the gate. Check the model files and enrollment data."), 503
            key = secrets.token_urlsafe(32)
            expires = time.monotonic() + 8 * 3600
            return jsonify(key=key)

    @app.route("/api/<action>", methods=["GET", "POST"])
    def api(action):
        nonlocal leaving
        with lock:
            expire()
            token = request.headers.get("X-Gate-Key", "")
            if not gate or not token.isascii() or not secrets.compare_digest(token, key):
                abort(401)
            if request.method in ("GET", "HEAD"):
                if action == "frame":
                    jpeg = gate.frame
                    return (jpeg, 200, {"Content-Type": "image/jpeg"}) if jpeg else ("", 204)
                if action == "history":
                    return jsonify(store.history(request.args.get("before", 0, type=int)))
                if action == "passes":
                    return jsonify(store.passes())
                abort(404)
            data = request.get_json(silent=True) or {}
            if not isinstance(data, dict):
                abort(400)
            try:
                if action == "state":
                    mode = data.get("mode")
                    if mode not in ("face", "qr", "pause"):
                        abort(400)
                    leaving = None
                    gate.view(mode)
                    return jsonify(**gate.state(), recent=store.history(limit=6), totals=store.today())
                if action == "issue":
                    return jsonify(store.issue(data))
                if action == "revoke":
                    store.revoke(data)
                elif action == "voice":
                    gate.speech.enabled = bool(data.get("enabled"))
                    gate.speech.messages.put("Voice announcements on." if gate.speech.enabled else "")
                elif action == "stop":
                    sign_out()
                elif action == "leave":
                    gate.view("pause")
                    leaving = time.monotonic()
                else:
                    abort(404)
            except (KeyError, TypeError, OverflowError):
                return jsonify(error="Check the pass details."), 400
            except ValueError as error:
                return jsonify(error=str(error)), 400
            return jsonify(ok=True)

    return app, expire, sign_out


def launch(root, args, start_gate):
    try:
        with urlopen(ORIGIN + "/status", timeout=1) as reply:
            if b"sentinel-local" in reply.read(256):
                if not args.background:
                    webbrowser.open(ORIGIN + "/")
                return
    except OSError:
        pass
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app, expire, sign_out = create_app(root, args, start_gate)
    server = make_server(HOST, PORT, app, threaded=True)
    server.timeout = 0.5
    try:
        if not args.background:
            print("Sentinel admin login", ORIGIN, flush=True)
            webbrowser.open(ORIGIN + "/")
        while True:
            server.handle_request()
            expire()
    except KeyboardInterrupt:
        pass
    finally:
        sign_out()
        server.server_close()
