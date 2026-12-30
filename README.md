# Sentinel Gate

[**Open Sentinel Gate**](https://shehar-e-yaar.github.io/Sentinel-Gate/) · [Local admin login](http://127.0.0.1:48731/) · [Wiring and operation](FinalGate/SETUP.txt)

**[Watch the gate demonstration on GitHub](demo/Sentinel-Gate-Demo.mp4)** · [Download the MP4](https://raw.githubusercontent.com/shehar-e-yaar/Sentinel-Gate/main/demo/Sentinel-Gate-Demo.mp4) · [Project code](FinalGate/)

Sentinel Gate is an Arduino Uno model with a servo, green LED and keypad. The laptop recognizes faces, checks a random movement and handles single-use QR passes. An administrator can also approve an unknown visitor on a paired phone. The Uno checks the keypad PIN independently.

In the 22-second video, the laptop prompts a head turn at about 6 seconds. The gate opens and the green LED lights up. At 18 seconds the dashboard shows that the gate has closed. The clip is mirrored horizontally, so the screen text appears reversed.

## Online team workspace

1. Open the [online dashboard](https://sentinel-gate-team.peppyjasmine256.chatgpt.site/) and sign in with your ChatGPT account.
2. Choose **Invite group** → **Copy invite link**. Send the private link to your teammates. Each member uses their own account. The regular dashboard link opens a separate workspace for a new user.
3. Try a face check with your own webcam, listen to the voice greeting, create and scan a visitor pass, or review shared activity. Face profiles stay in the browser until you reload or sign out.

The online gate is a simulation. It has its own history and QR passes. It cannot move the physical gate or view the gate laptop's camera. See the [online source and setup guide](online/README.md).

## Using the physical gate

1. Plug the Uno into the prepared laptop. Keep Arduino Serial Monitor closed.
2. Open [Sentinel Gate](https://shehar-e-yaar.github.io/Sentinel-Gate/) on that laptop and select **Arduino admin sign in**.
3. Sign in as `admin` using your local operator password. The dashboard starts recognition and finds the USB port automatically. You can also connect the Arduino after signing in.
4. In **Faces**, save a new profile, add angles to an existing profile or remove a person. Return to **Live gate** to follow a movement prompt, scan a visitor QR or pair a phone for approvals. See [the local guide](FinalGate/SETUP.txt) for pairing instructions.
5. Use **Visitor passes** to issue or revoke a pass. Save its QR image when prompted. **History** shows decisions and timestamps.
6. Choose **Sign out** or press **Q** to release the camera and serial port. The powered keypad continues to work.

For the physical gate, sign-in, the camera, Windows voice announcements, face matching, USB control and SQLite records run on the laptop. The local login works offline after installation.

## Installation

### 1. Prepare the Arduino

Install the Arduino Servo library. In the same directory as `FinalGate.ino`, create an untracked file named `gate_pin.h` with the following declaration. Replace the placeholder with your own four to eight digits before compiling.

```cpp
const char password[] = "REPLACE_WITH_DIGITS";
```

Open `FinalGate/FinalGate.ino` in Arduino IDE, choose Arduino Uno and the correct port, and upload once. Follow the [wiring and calibration notes](FinalGate/SETUP.txt) before connecting the linkage.

| Component | Connection |
| --- | --- |
| Keypad rows R1–R4 | D3–D6 in order |
| Keypad columns C1–C4 | D7–D10 in order |
| Green LED | D11 through a 220–330 Ω resistor to the anode, cathode to GND |
| Positional servo | Signal on D12, suitable separate supply, shared ground |
| Webcam and speakers | Built into the laptop |

### 2. Prepare Windows

Use Python 3.13 and PowerShell from the repository directory. Keep the installation in a stable folder so the Windows shortcut can find it.

```powershell
Set-Location FinalGate
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_models.py
.\.venv\Scripts\python.exe face_door.py enroll
```

Enter the person's name and press Space to capture each of three views. Repeat enrollment for each person who agrees to be enrolled. The model downloader checks the published file hashes for [YuNet](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet) and [SFace](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_recognition_sface). Their respective licenses are in those directories.

For optional blink prompts, use a fresh virtual environment and replace `opencv-python` in `requirements.txt` with `opencv-contrib-python` before installing the requirements. Then run the following inside `FinalGate`. Head movement checks work without this addition.

```powershell
.\.venv\Scripts\python.exe -m pip install mediapipe==1.5.0
.\.venv\Scripts\python.exe download_models.py --blink
```

### 3. Enable website sign-in

```powershell
.\.venv\Scripts\python.exe windows_startup.py install
.\.venv\Scripts\python.exe face_door.py run
```

The second command opens the first local login. Set your admin password now. If you already issued passes in an earlier installation, use the existing operator password. This is separate from the Arduino PIN. Keep the terminal open for this first session. At your next Windows sign-in, the **Sentinel Gate Launcher** shortcut starts the local login in the background.

The admin console runs on `127.0.0.1:48731` or port `48733` when an older launcher is running. Camera and board access start after login. Phone pairing temporarily starts a separate HTTPS service on the chosen private network at port `48732`. To disable automatic startup, run `.\.venv\Scripts\python.exe windows_startup.py remove` and sign out of Windows. To run manually, use `.\.venv\Scripts\python.exe face_door.py run`. If multiple boards are attached, disconnect other boards or supply `--port COM9` to a fresh manual launcher, substituting the actual port.

## Scope and privacy

This is a classroom model. A camera may accept a photograph. The board follows a timed closing sequence and has no obstruction or position sensor. A grant records controller acceptance, not a confirmed crossing. A QR pass is consumed just before the command is sent, even if its acknowledgement is lost. The dashboard only records keypad decisions while connected.

Keep local PINs, QR images, credentials, face samples and activity databases private. These files are excluded from the public repository. GitHub Pages serves the launcher from `docs/`. The hosted frontend and API use the code in `online/`.
