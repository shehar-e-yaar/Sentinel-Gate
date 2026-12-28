"""Install or remove this user's visible Sentinel shortcut in Windows Startup."""
import argparse
from pathlib import Path
import subprocess
import sys

import win32com.client

root = Path(__file__).resolve().parent
shell = win32com.client.Dispatch("WScript.Shell")
startup = Path(shell.SpecialFolders("Startup"))
path = startup / "Sentinel Gate Launcher.lnk"
pythonw = Path(sys.executable).with_name("pythonw.exe")
parser = argparse.ArgumentParser()
parser.add_argument("action", choices=["install", "remove"])
args = parser.parse_args()
if path.exists() and str(root / "face_door.py").casefold() not in shell.CreateShortcut(str(path)).Arguments.casefold():
    raise SystemExit("A different Sentinel installation owns this shortcut. Remove it from that folder first.")
if args.action == "remove":
    path.unlink(missing_ok=True)
    print("Automatic startup disabled. The current launcher exits when Windows signs out.")
else:
    if not pythonw.exists() or not (root / "face_door.py").is_file():
        raise SystemExit("Check the Python installation and the FinalGate folder.")
    shortcut = shell.CreateShortcut(str(path))
    shortcut.TargetPath = str(pythonw)
    shortcut.Arguments = subprocess.list2cmdline([str(root / "face_door.py"), "run", "--background"])
    shortcut.WorkingDirectory = str(root)
    shortcut.Description = "Sentinel local admin sign-in. Camera and USB start after login."
    shortcut.Save()
    print("Windows Startup shortcut installed for the current user:", path)
