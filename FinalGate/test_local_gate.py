"""Run with python -m unittest test_local_gate. No real camera, USB or LAN required."""
import base64
import hashlib
import ipaddress
import socket
import ssl
import threading
import http.client
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from access_store import Store
import dashboard
from gate_service import Gate
from liveness import pose
from phone_review import Phone

A = np.array([1., 0., 0.])
B = np.array([0., 1., 0.])
CENTER = (0., .56)
JPEG = cv2.imencode(".jpg", np.zeros((240,320,3),dtype=np.uint8))[1].tobytes()


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name)/"test.sqlite3")
        with patch("gate_service.Thread"), patch("gate_service.eye_reader",return_value=None):
            self.g = Gate(SimpleNamespace(), self.store, None, [("Ada", [A])])
        self.g.board = Mock()
        self.g.board.write.return_value = 5
        self.g.receive("Ready.")
        self.g.view("face")
        self.addCleanup(self.g.close)

    def frame(self, name="Ada", vector=A, position=CENTER, blink=None):
        now = time.monotonic()
        self.g.scan_face(int(vector is not None),name,now,vector,position,blink,JPEG,now)

    def challenge(self, action):
        with patch("liveness.secrets.choice",return_value=action):
            for _ in range(5):
                self.frame()
        self.assertIsNotNone(self.g.challenge)
        self.g.board.write.assert_not_called()

    def visitor(self):
        self.frame(None)
        self.g.unknown_since -= 1.3
        self.frame(None)
        return self.g.visitor["id"]

    def test_four_directions(self):
        for action, target in [("left",(.2,.56)),("right",(-.2,.56)),("down",(0,.74)),("up",(0,.39))]:
            self.g.reset_scan()
            self.g.board.reset_mock()
            self.challenge(action)
            for _ in range(2):
                self.frame(position=target)
            self.g.board.write.assert_not_called()
            for _ in range(4):
                self.frame()
            self.g.board.write.assert_called_once_with(b"OPEN\n")
            self.g.receive("Access granted.")
            self.g.receive("CLOSED")

    def test_two_blinks(self):
        self.challenge("blink")
        for value in [.1,.9,.1,.1,.95,.1]:
            self.frame(blink=value)
        self.g.board.write.assert_not_called()
        for _ in range(3):
            self.frame()
        self.g.board.write.assert_called_once_with(b"OPEN\n")

    def test_static_and_timeout(self):
        self.challenge("right")
        for _ in range(10):
            self.frame()
        self.g.challenge.deadline = time.monotonic() - 1
        self.frame()
        self.g.board.write.assert_not_called()
        self.assertEqual(self.store.history()[0]["method"],"Liveness")

    def test_pose_invariance(self):
        points = np.array([100,100,180,100,140,142,118,177,162,177])
        np.testing.assert_allclose(pose([0]*4+list(points)),pose([0]*4+list(points*2+55)))

    def test_face_switch(self):
        self.challenge("left")
        self.frame("Other",B)
        self.assertIsNone(self.g.challenge)
        self.g.board.write.assert_not_called()

    def test_dropped_frame_then_recovery(self):
        self.challenge("left")
        self.frame(position=(.2,.56))
        self.frame(None,None)
        self.assertEqual(self.g.state()["challenge"]["progress"],"Tracking paused")
        self.frame(None,A,(.2,.56))
        self.assertFalse(self.g.challenge.returning)
        self.frame()
        self.frame(position=(.2,.56))
        self.assertFalse(self.g.challenge.returning)
        self.frame(position=(.2,.56))
        self.assertTrue(self.g.challenge.returning)
        self.frame()
        self.frame()
        self.frame(None,B)
        self.frame()
        self.frame()
        self.g.board.write.assert_not_called()
        self.frame()
        self.g.board.write.assert_called_once_with(b"OPEN\n")
        self.assertEqual(self.store.history(),[])

    def test_gap_cannot_complete_blink(self):
        self.challenge("blink")
        self.frame(blink=.1)
        self.frame(blink=.9)
        self.frame(None,None)
        self.frame(blink=.1)
        self.assertEqual(self.g.challenge.blinks,0)
        self.g.board.write.assert_not_called()

    def test_tracking_gap_expires(self):
        self.challenge("left")
        self.frame(None,None)
        self.g.challenge.lost_since -= .95
        self.frame()
        self.assertIsNone(self.g.challenge)
        self.assertEqual(self.store.history()[0]["reason"],"Face lost during live check")
        self.g.board.write.assert_not_called()

    def test_unrecognized_face_cannot_resume(self):
        self.challenge("left")
        self.frame(None,B)
        for _ in range(4):
            self.frame(None,A,(.2,.56))
        self.assertFalse(self.g.challenge.returning)
        self.g.challenge.lost_since -= 1
        self.frame()
        self.assertIsNone(self.g.challenge)
        self.g.board.write.assert_not_called()

    def test_second_person_immediately_cancels(self):
        self.challenge("up")
        self.g.scan_face(2,None,time.monotonic(),None,None,None,JPEG)
        self.assertIsNone(self.g.challenge)
        self.g.board.write.assert_not_called()

    def test_replay_and_presence(self):
        code = self.visitor()
        self.g.review("approve",code)
        with self.assertRaises(ValueError):
            self.g.review("approve",code)
        self.g.board.write.assert_not_called()
        self.frame(None)
        self.frame(None)
        self.g.board.write.assert_called_once_with(b"OPEN\n")
        self.assertIsNone(self.g.visitor)

    def test_deny_expire_switch_pause_and_exit(self):
        for event in ("deny","expire","switch","leave","pause","keypad","stale"):
            self.g.reset_scan()
            self.g.view("face")
            code = self.visitor()
            if event=="deny":
                self.g.review("deny",code)
            if event=="expire":
                self.g.visitor["until"] -= 31
            if event=="switch":
                self.g.review("approve",code)
                self.frame(None,B)
            if event=="leave":
                self.frame(None,None)
            if event=="pause":
                self.g.view("pause")
            if event=="keypad":
                self.g.receive("Access granted.")
                self.g.receive("CLOSED")
            if event=="stale":
                self.g.last_face_frame -= 3
            with self.assertRaises(ValueError):
                self.g.review("approve",code)
            self.assertIsNone(self.g.visitor)
            self.g.board.write.assert_not_called()

    def test_idle_phone_connection_does_not_block_tls_or_shutdown(self):
        phone=Phone(Path(__file__).parent,self.g,ipaddress.ip_interface("127.0.0.1/32"),port=0)
        host,port=phone.server.server_address
        # Simulate a browser opening TCP and waiting before sending ClientHello.
        idle=socket.create_connection((host,port),timeout=2)
        done=threading.Event()
        def shutdown():
            phone.close()
            done.set()
        try:
            with self.subTest("second connection can load the phone page"):
                context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                # Test client uses a pinned fingerprint for the loopback instance.
                context.check_hostname=False
                context.verify_mode=ssl.CERT_NONE
                conn=http.client.HTTPSConnection(host,port,context=context,timeout=2)
                try:
                    conn.connect()
                    fingerprint=hashlib.sha256(conn.sock.getpeercert(True)).digest().hex(":").upper()
                    self.assertEqual(fingerprint,phone.fingerprint)
                    conn.request("GET","/")
                    response=conn.getresponse()
                    self.assertEqual(response.status,200)
                    self.assertIn(b"Visitor approval",response.read())
                finally:
                    conn.close()
            threading.Thread(target=shutdown,daemon=True).start()
            self.assertTrue(done.wait(1.5),"shutdown blocked on the idle phone")
        finally:
            idle.close()
            if not done.is_set():
                done.wait(2)

    def test_pairing_and_decision(self):
        phone=Phone(Path(__file__).parent,self.g,ipaddress.ip_interface("127.0.0.1/32"),port=0)
        self.addCleanup(phone.close)
        client=phone.server.app.test_client()
        def send(body,key,origin=None):
            return client.post("/review",json=body,base_url=phone.origin,
                headers={"X-Review-Key":key,"Origin":origin or phone.origin})
        raw=base64.b64decode(phone.qr.split(",")[1])
        qr=cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(raw,np.uint8),0))[0]
        self.assertTrue(qr.startswith(phone.origin+"/#pair="))
        secret=qr.split("pair=")[1]
        self.assertEqual(send({},"bad").status_code,401)
        self.assertEqual(send({"pair":True},secret,"https://example.org").status_code,403)
        token=send({"pair":True},secret).get_json()["key"]
        self.assertEqual(send({"pair":True},secret).status_code,401)
        self.assertEqual(client.get("/console",base_url=phone.origin).status_code,404)
        code=self.visitor()
        self.assertEqual(send({},token).get_json()["visitor"]["id"],code)
        body={"decision":"approve","id":code}
        self.assertEqual(send(body,token).status_code,200)
        self.assertEqual(send(body,token).status_code,409)
        self.frame(None)
        self.g.board.write.assert_called_once_with(b"OPEN\n")

    def test_grant_needs_arduino_acknowledgement(self):
        self.g.review("approve",self.visitor())
        self.frame(None)
        self.g.board.write.assert_called_once_with(b"OPEN\n")
        self.assertEqual(self.g.phase,"Sending")
        self.assertEqual(self.store.history(),[])
        self.g.receive("Access granted.")
        self.assertEqual(self.g.phase,"Granted")
        self.assertEqual(self.store.history()[0]["reason"],"Arduino accepted entry")

    def test_slow_gate_start_does_not_block_dashboard(self):
        started=threading.Event()
        release=threading.Event()
        def start(*args):
            started.set()
            release.wait(5)
            return Mock()
        app,expire,close=dashboard.create_app(Path(self.tmp.name),SimpleNamespace(),start)
        self.addCleanup(close)
        def signin():
            app.test_client().post("/signin",base_url=dashboard.ORIGIN,
                headers={"Origin":dashboard.ORIGIN,"X-Sentinel":"login"},
                json=dict(username="admin",password="test-only123",confirm="test-only123"))
        login=threading.Thread(target=signin,daemon=True)
        login.start()
        try:
            self.assertTrue(started.wait(4))
            before=time.monotonic()
            expire()
            response=app.test_client().get("/status",base_url=dashboard.ORIGIN)
            self.assertEqual(response.status_code,200)
            self.assertLess(time.monotonic()-before,1)
        finally:
            release.set()
            login.join(timeout=2)

    def test_only_physical_signin(self):
        start=Mock()
        app,_,close=dashboard.create_app(Path(self.tmp.name),SimpleNamespace(),start)
        self.addCleanup(close)
        client=app.test_client()
        def login(**fields):
            return client.post("/signin",base_url=dashboard.ORIGIN,
                headers={"Origin":dashboard.ORIGIN,"X-Sentinel":"login"},
                json=dict(username="admin",password="example123",confirm="example123",**fields))
        self.assertEqual(login(gate="simulation").status_code,400)
        start.assert_not_called()
        self.assertEqual(login().status_code,200)
        self.assertEqual(start.call_args.args[1].path.name,"gate_activity.sqlite3")
        self.assertEqual(list(Path(self.tmp.name).glob("gate_*.sqlite3")),[start.call_args.args[1].path])


if __name__=="__main__":
    unittest.main()
