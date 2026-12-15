# iRasync

**MOZA × iRacing Rotary Knob Synchronizer** is a compact Windows utility that maps the 12 physical positions of MOZA wheel rotary knobs to Traction Control (TC) and ABS settings in iRacing. It uses vJoy button pulses and live iRacing telemetry to move settings only when a mapped wheel button is pressed.

## Features

- Dark, compact dashboard for MOZA, iRacing, and vJoy connection status.
- Live TC and ABS telemetry and track status.
- Learn physical MOZA button assignments for every knob position.
- Configure each position's target value independently.
- Test four vJoy outputs without needing to be on track.
- Feedback-based synchronization that releases each pulse, checks telemetry, and stops safely if the game does not respond.
- Automatically creates and safely updates `config.json` beside `irasync.py`.

## Requirements

- Windows 10 or later.
- Python 3.10+ with Tcl/Tk included. The [Python 3.12.10 Windows release](https://www.python.org/downloads/release/python-31210/) is a known-compatible choice for the supplied dependencies. See the [Windows installation guide](https://docs.python.org/3.12/using/windows.html) and ensure Tcl/Tk is selected in the installer.
- A MOZA wheel and its Windows driver/software.
- iRacing and the iRacing SDK.
- The vJoy virtual joystick driver.

### Installation links

- **Python:** [Python 3.12.10 for Windows](https://www.python.org/downloads/release/python-31210/) · [Python Windows install guide](https://docs.python.org/3.12/using/windows.html)
- **MOZA wheel software and drivers:** [Official MOZA downloads](https://support.mozaracing.com/en/support/solutions/articles/70000628053-moza-pit-house-downloads)
- **iRacing:** [Official iRacing install instructions](https://support.iracing.com/support/solutions/articles/31000133472-how-do-i-download-and-install-the-iracing-software-). The iRacing SDK telemetry is available when the simulator is installed and running; no separate SDK installer is required for iRasync.
- **vJoy Windows driver:** [Signed vJoy 2.2.2.0 release from the BrunnerInnovation community fork](https://github.com/BrunnerInnovation/vJoy/releases/latest), whose release notes state Windows 10/11 support. This is separate from the Python package. The [original vJoy SourceForge project](https://sourceforge.net/projects/vjoystick/) is an alternative legacy distribution; check its Windows compatibility notes before installing.
- **Python packages:** [pygame on PyPI](https://pypi.org/project/pygame/) · [pyirsdk on PyPI](https://pypi.org/project/pyirsdk/) · [pyvjoy on PyPI](https://pypi.org/project/pyvjoy/)

Install the Python packages from PowerShell (links above are useful if you want to inspect a package first):

```powershell
py -m pip install pygame pyirsdk pyvjoy
```

`pyvjoy` is only the Python interface. The separate vJoy driver must also be installed and its virtual device enabled.

## Install vJoy

1. Install the [signed Windows 10/11 vJoy release](https://github.com/BrunnerInnovation/vJoy/releases/latest) (or another build that explicitly supports your Windows version).
2. Open **Configure vJoy** and enable a virtual device (device ID 1 is the iRasync default).
3. Ensure the device has at least four buttons enabled.
4. If iRasync cannot connect, run the vJoy configuration utility and iRasync with compatible Windows permissions.

## Launch

Place `irasync.py` in a folder where you can write files, then run:

```powershell
py .\irasync.py
```

The first launch writes a default `config.json` in that same folder. The default physical button numbers are placeholders. iRasync leaves synchronization disabled until you save the completed physical maps. The dashboard and vJoy tests remain available while mappings are incomplete.

## Configure the MOZA knobs

1. Connect the wheel and open **Knob configuration**.
2. For each of the 12 TC positions and 12 ABS positions, choose a target value from 0 to 12.
3. Click **Learn** beside a position. Turn or press the corresponding physical wheel control once. Only the device matching the configured wheel-name text is captured.
4. Repeat for the other positions. Physical button numbers must be unique within each knob; the same number may be used once in TC and once in ABS.
5. Check **Both 12-position maps are complete**, then click **Save Configuration** when both maps and target values are correct. Successful Learn actions are saved immediately, but the initial placeholder maps do not enable synchronization until you confirm both maps and save.

The wheel is identified by the **Wheel name contains** setting, which defaults to `MOZA`. If the detected joystick name differs, change this text to a distinctive part of its device name and save.

## Bind the vJoy outputs in iRacing

1. Open iRacing's Controls settings.
2. Select the **vJoy testing** tab in iRasync.
3. Click **TC UP**, **TC DOWN**, **ABS UP**, and **ABS DOWN** one at a time.
4. For each click, bind the single button press shown by iRacing to the corresponding control.

Each test click sends one press and a timed release. It does not need a connected iRacing session or an on-track car. Test pulses are blocked while a synchronization is active so they cannot interfere.

## How synchronization works

Synchronization is triggered only by a press on a mapped MOZA button; iRasync does not continuously force knob positions. The player must be on track and iRacing must provide valid telemetry.

For a selected TC or ABS target, iRasync reads the current value, presses the configured UP or DOWN vJoy output once, releases it, waits, then reads telemetry again. It stops at the target, if telemetry stops changing, if the car leaves the track, if iRacing disconnects, or after at most 12 pulses for that knob event. TC and ABS have separate synchronization state, and a new position safely replaces an in-progress operation for the same knob.

## Configuration file

`config.json` is generated beside `irasync.py`. Normal setup is available in the GUI; manual JSON editing is not needed. It includes:

- `wheel_name_match` and `vjoy_device_id`.
- `pulse_press_ms`, `pulse_delay_ms`, and the independent `test_pulse_ms`.
- Four configurable vJoy output button numbers.
- `tc_buttons` / `abs_buttons`, mapping physical button numbers to knob positions.
- `tc_targets` / `abs_targets`, mapping each position to an in-game target value.
- `mappings_configured`, which keeps placeholder defaults from triggering synchronization.

The default targets are position 1 → value 1 through position 12 → value 12. A target value of 0 is allowed for cars/settings that support it. Pulse times, button numbers, and physical assignments must be positive integers; target values must be 0–12.

## Troubleshooting

- **MOZA wheel shows Disconnected:** connect the wheel, check its Windows driver, then set **Wheel name contains** to part of its joystick name. Other controllers are ignored.
- **iRacing shows Disconnected:** start iRacing and confirm the iRacing SDK is available. The GUI and vJoy output tests can still be used without a session.
- **Telemetry is unavailable:** confirm iRacing is connected and that the car is on track before synchronizing.
- **vJoy shows Disconnected or test pulses do not light a button:** install and enable the vJoy driver/device, verify the configured device ID and button count, and restart iRasync. iRasync checks that pyvjoy's interface DLL matches the installed driver and uses the matching DLL from the standard vJoy installation folder when available. If no matching interface DLL is available, repair or reinstall vJoy so its driver and interface DLL versions match.
- **The setting does not move:** verify the four controls are bound in iRacing, check the vJoy test buttons first, and confirm the physical maps are saved. Synchronization stops rather than repeating pulses when telemetry does not change.
- **A button is rejected while learning:** the same physical button is already assigned to another position in that knob. Choose a different button or update the existing assignment.
- **Python reports a missing package:** run `py -m pip install pygame pyirsdk pyvjoy` with the Python installation used to launch iRasync.
