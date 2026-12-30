"""A short-lived, single-phone reviewer. Never serve the admin console on the LAN."""
from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import secrets
import socket
import ssl
import tempfile
import threading
import time

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.serving import make_server, WSGIRequestHandler

from access_store import qr_image

PHONE_PORT = 48732


class PhoneRequest(WSGIRequestHandler):
    # Bound both the initial TLS exchange and idle reads on this connection.
    timeout = 5


def interfaces():
    import psutil
    stats = psutil.net_if_stats()
    choices = []
    for name, addrs in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        for a in addrs:
            if a.family != socket.AF_INET or not a.netmask:
                continue
            interface = ipaddress.ip_interface(f"{a.address}/{a.netmask}")
            if any(interface.ip in ipaddress.ip_network(net) for net in
                   ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")):
                choices.append((name, interface))
    return sorted(choices, key=lambda x: ("wi-fi" not in x[0].lower(), x[0]))


def context_for(ip):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Sentinel Gate")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
            .sign(key, hashes.SHA256()))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory() as tmp:
        pem = Path(tmp) / "session.pem"
        pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
        tls.load_cert_chain(pem)
    return tls, cert.fingerprint(hashes.SHA256()).hex(":").upper()


class Phone:
    def __init__(self, root, gate, interface, port=PHONE_PORT):
        self.lock = threading.RLock()
        self.gate = gate
        self.pair_code = secrets.token_urlsafe(32)
        self.key = None
        self.until = time.monotonic() + 120
        self.last_seen = 0
        self.network = interface.network
        self.root = root
        tls, self.fingerprint = context_for(interface.ip)
        self.server = make_server(str(interface.ip), port, self.app(), threaded=True,
                                  ssl_context=tls, request_handler=PhoneRequest)
        # Defer TLS to the first read in each worker. A browser can preconnect
        # without sending a handshake, which must never block accept/shutdown.
        self.server.socket.do_handshake_on_connect = False
        self.origin = f"https://{interface.ip}:{self.server.server_port}"
        self.qr = qr_image(self.origin + "/#pair=" + self.pair_code)
        threading.Thread(target=self.server.serve_forever, args=(.1,), daemon=True).start()

    def close(self):
        with self.lock:
            self.key = self.pair_code = self.qr = None
            self.until = 0
        self.server.shutdown()
        self.server.server_close()

    def status(self, details=False):
        with self.lock:
            now = time.monotonic()
            result = dict(active=bool(self.key), online=bool(self.key) and now-self.last_seen < 5,
                          seconds=max(0, self.until-now), address=self.origin)
            if details:
                result.update(image=self.qr, fingerprint=self.fingerprint)
            return result

    def app(self):
        app = Flask("phone", static_folder=None)
        app.config["MAX_CONTENT_LENGTH"] = 2048

        @app.before_request
        def restrict():
            if (request.host_url.rstrip("/") != self.origin or
                    ipaddress.ip_address(request.remote_addr) not in self.network or
                    time.monotonic() >= self.until):
                abort(403)
            if request.method == "POST" and request.headers.get("Origin") != self.origin:
                abort(403)

        @app.after_request
        def private(response):
            response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"})
            return response

        @app.get("/")
        def index():
            return send_from_directory(self.root / "web", "phone.html")

        @app.get("/<asset>")
        def assets(asset):
            if asset not in ("phone.js", "phone.css"):
                abort(404)
            return send_from_directory(self.root / "web", asset)

        @app.post("/review")
        def review():
            data = request.get_json(silent=True)
            token = request.headers.get("X-Review-Key", "")
            if not isinstance(data, dict) or not token or not token.isascii():
                abort(401)
            with self.lock:
                now = time.monotonic()
                if now >= self.until or self.gate.stop.is_set():
                    abort(401)
                if data.get("pair") is True:
                    if not self.pair_code or not secrets.compare_digest(self.pair_code, token):
                        abort(401)
                    self.pair_code = self.qr = None
                    self.key = secrets.token_urlsafe(32)
                    self.until = now + 3600
                    return jsonify(key=self.key)
                if not self.key or not secrets.compare_digest(self.key, token):
                    abort(401)
                self.last_seen = now
                try:
                    return jsonify(self.gate.review(data.get("decision"), data.get("id"), "Phone"))
                except ValueError as exc:
                    return jsonify(error=str(exc)), 409
        return app
