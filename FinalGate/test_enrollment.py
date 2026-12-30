"""No hardware, personal files or real faces are used by these tests."""
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np

import dashboard
import face_door
from enrollment import Enrollment
from liveness import pose, Challenge

A = np.array([[1.,0.,0.]], dtype=np.float32)
B = np.array([[0.,1.,0.]], dtype=np.float32)
POSES = [(0,.56),(.11,.56),(-.12,.56),(0,.45),(0,.68)]


def capture(draft, name, feature):
    for i, position in enumerate(POSES):
        for j in range(3):
            draft.observe(1,name,feature,position,i+j*.2)


class EnrollmentTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for key,file in [("DATABASE","authorized.sqlite3"),("PROFILE","authorized.npy"),
                         ("ORIGINAL_NAME","original_name.txt")]:
            change = patch.object(face_door,key,self.root/file)
            change.start()
            self.addCleanup(change.stop)
        np.save(face_door.PROFILE,np.stack([A]*3))

    def test_legacy_and_database_updates(self):
        previous = face_door.PROFILE.read_bytes()
        face_door.save_person("Another", [B]*3)
        for name,feature in [("Original user",A),("Another",B)]:
            face_door.save_person(name, [feature]*5, True)
        self.assertEqual(face_door.PROFILE.read_bytes(), previous)
        profiles=face_door.load_profiles()
        self.assertEqual([(n,len(v)) for n,v in profiles],[("Original user",8),("Another",8)])
        self.assertTrue(np.array_equal(profiles[0][1][0],A))
        self.assertTrue(np.array_equal(profiles[1][1][-1],B))
        with self.assertRaises(ValueError):
            face_door.save_person("another",[B]*5)
        np.save(face_door.PROFILE,np.stack([B]*3))
        self.assertEqual(len(face_door.load_profiles()[0][1]),3)

    def test_enrollment_rejects_wrong_people(self):
        roster=face_door.load_profiles()
        with self.assertRaises(ValueError):
            Enrollment("original USER",False,roster,.5)
        draft=Enrollment("Original user",True,roster,.5)
        capture(draft,None,B)
        self.assertEqual(len(draft.samples),0)
        for i in range(3):
            draft.observe(1,"Original user",A,POSES[0],i*.2)
        for i in range(3):
            draft.observe(2,None,None,None,1+i*.2)
        capture(draft,None,B)
        self.assertEqual(len(draft.samples),1)
        capture(draft,"Original user",A)
        self.assertTrue(draft.status()["complete"])

    def test_vertical_tracking_ignores_mouth_and_chin(self):
        def head(y, mouth):
            return pose([0]*4+[100,100,200,100,150,y]+mouth)
        straight=head(155,[110,190,190,190])
        self.assertEqual(straight,head(155,[0]*4))
        up=head(144,[float("nan")]*4)
        down=head(166,[0]*4)
        draft=Enrollment("New",False,[],.5)
        for index,view in enumerate([straight,(.12,.55,0),(-.12,.55,0),up,down]):
            for i in range(3):
                draft.observe(1,None,A,view,index+i*.2)
        self.assertTrue(draft.status()["complete"])
        c=Challenge("New",A,straight,"up",100)
        for view in [straight,head(155,[0]*4),down,down]:
            self.assertFalse(c.update(view,None,"New"))
        self.assertFalse(c.returning)
        for _ in range(2):
            c.update(up,None,"New")
        self.assertTrue(c.returning)
        self.assertEqual([c.update(straight,None,"New") for _ in range(3)],[False,False,True])

    def test_enrollment_side_tilts_keep_completed_views(self):
        for step in (3,4):
            draft=Enrollment("New",False,[],.5)
            for index,view in enumerate(POSES[:step]):
                for i in range(3):
                    draft.observe(1,None,A,(*view,0),index+i*.2)
            draft.use_tilts(step)
            self.assertEqual(len(draft.samples),step)
            self.assertIn("ear",draft.status()["instruction"])
            for roll in [0, -16 if step==3 else 16]:
                for i in range(3):
                    draft.observe(1,None,A,(0,.56,roll),5+i*.2)
            self.assertEqual(len(draft.samples),step)
            for index,roll in enumerate([15,-15][step-3:]):
                for i in range(3):
                    draft.observe(1,None,A,(0,.56,roll),6+index+i*.2)
            self.assertTrue(draft.status()["complete"])

    def test_remove_legacy_without_database(self):
        face_door.remove_person("Original user",np.stack([A]*3))
        self.assertFalse(face_door.PROFILE.exists())
        self.assertFalse(face_door.DATABASE.exists())
        self.assertEqual(face_door.load_profiles(),[])

    def test_removal_only_affects_selected_profile(self):
        face_door.save_person("Another",[B]*3)
        for name,feature in [("Original user",A),("Another",B)]:
            face_door.save_person(name,[feature]*5,True)
        before=dict(face_door.load_profiles())
        with self.assertRaises(ValueError):
            face_door.remove_person("Original user",before["Another"])
        face_door.remove_person("Original user",before["Original user"])
        after=face_door.load_profiles()
        self.assertEqual(len(after),1)
        self.assertTrue(np.array_equal(after[0][1],before["Another"]))
        self.assertFalse(face_door.PROFILE.exists())
        face_door.remove_person("Another",before["Another"])
        self.assertEqual(face_door.load_profiles(),[])
        db=sqlite3.connect(face_door.DATABASE)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM face_views").fetchone()[0],0)
        finally:
            db.close()

    def test_admin_web_save_and_cancel(self):
        def start(args,store):
            with patch("gate_service.Thread"),patch("gate_service.eye_reader",return_value=None):
                gate=face_door.start_gate(args,store)
            self.g=gate
            gate.board=Mock()
            return gate
        app,_,close=dashboard.create_app(self.root,SimpleNamespace(),start)
        self.addCleanup(close)
        client=app.test_client()
        pw="test-only123"
        headers={"Origin":dashboard.ORIGIN,"X-Sentinel":"login"}
        def post(path,**data):
            return client.post(path,base_url=dashboard.ORIGIN,headers=headers,json=data)
        self.assertEqual(post("/api/enroll",action="begin",name="New").status_code,401)
        with patch("face_door.models",return_value=(None,None)):
            signin=post("/signin",username="admin",password=pw,confirm=pw)
        headers["X-Gate-Key"]=signin.get_json()["key"]
        def action(operation,**data):
            return post("/api/enroll",action=operation,**data)
        self.assertEqual(action("begin",name="New").status_code,400)
        post("/api/state",mode="enroll")
        first=action("begin",name="New").get_json()["draft"]["id"]
        self.assertEqual(action("save",id=first,password=pw).status_code,400)
        action("cancel",id=first)
        self.assertFalse(face_door.DATABASE.exists())
        second=action("begin",name="New").get_json()["draft"]["id"]
        capture(self.g.draft,None,B)
        self.assertEqual(action("save",id=second,password="wrongPass").status_code,403)
        self.assertFalse(face_door.DATABASE.exists())
        self.assertEqual(action("save",id=first,password=pw).status_code,400)
        saved=action("save",id=second,password=pw)
        self.assertEqual(saved.status_code,200)
        self.assertEqual(len(self.g.profiles),2)
        self.assertEqual(len(self.g.profiles[1][1]),5)
        version=saved.get_json()["version"]
        def remove(password,ver=version):
            return action("remove",name="New",password=password,version=ver)
        self.assertEqual(remove("bad-password").status_code,403)
        self.assertEqual(remove(pw,"stale").status_code,400)
        self.assertEqual(len(face_door.load_profiles()),2)
        self.assertEqual(action("save",id=second,password=pw).status_code,400)
        self.g.board.write.assert_not_called()
        action("begin",name="New",existing=True)
        self.assertEqual(remove(pw).status_code,400)
        post("/api/state",mode="face")
        self.assertIsNone(self.g.draft)
        self.assertEqual(remove(pw).status_code,400)
        post("/api/state",mode="enroll")
        response=remove(pw)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.get_json()["people"],[{"name":"Original user","samples":3}])
        self.assertEqual(len(self.g.profiles),1)
        self.assertEqual(len(face_door.load_profiles()),1)
        self.assertEqual(remove(pw).status_code,400)
        self.g.board.write.assert_not_called()
