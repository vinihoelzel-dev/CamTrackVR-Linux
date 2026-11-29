# CamTrackVR technical report

> **Documento histórico (movido para `docs/` em 2026-11-29).** O conteúdo
> descreve o pipeline corporal e o protótipo do driver como estavam antes da
> auditoria de 2026-11-29. O estado verificado atual está em `AGENT.md` §4.
> Onde este texto divergir do `AGENT.md`, vale o `AGENT.md`. Em particular:
> o app Android já existe e envia pose/vídeo, mas o caminho estéreo do
> compositor SteamVR continua não implementado.

## Architecture

Capture, inference, filtering, OSC, and Qt rendering are separated. The capture
thread owns the `VideoCapture`; inference reads only the newest frame; UI snapshot
handoffs are single-slot; and OSC transmits on an independent rate-limited thread.
No handoff grows an unbounded queue.

## Coordinate pipeline

1. MediaPipe Pose world landmarks are used, not normalised image coordinates.
2. The hip midpoint is the exact body origin.
3. Base conversion is `X_v=-x_mp`, `Y_v=-y_mp`, `Z_v=-z_mp`.
4. Optional axis inversion, mirroring, global yaw, depth scale and uniform scale
   are applied explicitly.
5. The hip root is translated to floor/hip calibration height.
6. The final tracker set is smoothed and sent to the VRChat protocol.

## Calibration

Mandatory gates are orientation, scale and floor. Motion checks are informative
and non-critical. A profile is ready only when the stored critical checks pass
and the current neutral-pose relationship checks pass.

## Verification status

Passed in this build:

* Synthetic geometry and real-photo geometry verification.
* Hip origin exactness, vertical relationship, left/right, floor and finiteness.
* Offscreen Qt startup and screenshot generation for all tabs.
* In-process OSC test-mode and address/value shape.
* Conservative live defaults use hip/feet; optional chest and upper-arm slots
  are configurable and are checked with upper-body tracking enabled.
* DS4/mouse mode router and native-driver wire packet are covered by unit tests.
* VRChat ID 7/8 elbow geometry now uses elbow positions and shoulder-to-elbow
  orientation, matching the documented upper-arm slots.
* The SteamVR driver now builds on Linux and registers a prototype 3DOF HMD
  alongside the two existing virtual controllers. The HMD consumes the new
  versioned CTHP pose packet on loopback UDP 9003.
* The SteamVR runtime loaded the CamTrackVR HMD, marked it active, and driver
  logs showed the simulated quaternion changing at roughly one-second intervals.
* An initial Kotlin Android SensorManager/UDP sender exists in `android_hmd/`;
  its debug APK compiled and was installed on a Redmi Note 8. Real phone pose
  packets reached the SteamVR driver at about 100 Hz. Recentering produced a
  neutral quaternion. With the phone mounted landscape in the Shinecon G06,
  yaw was confirmed on OpenVR Y: quaternion Y changed from about +0.64 to -0.64
  while X and Z stayed near zero. The final portion of the manual test was
  imprecise because the headset had to be removed. Streaming continued over
  Wi-Fi with USB/ADB disconnected. A separate pitch test varied mainly
  quaternion X (about -0.36 to +0.27), with Y/Z small early in the movement;
  its final portion was also imprecise when removing the headset. A roll test
  varied mainly quaternion Z (about -0.02 to +0.34), with X/Y small. Yaw,
  pitch and roll were all tested with the phone mounted in the G06.

Unverified:

* Physical Logitech C270 quality and reconnect behavior in the target session.
* SteamVR/VRChat OSC reception with a live VRChat session.
* Long-session yaw drift and phone sleep/reconnect
  behavior. The HMD's temporary IVRDisplayComponent geometry is not calibrated
  and does not stream composed stereo frames to Android.
* Live Camera2-to-PC video delivery. The Android app now has a MediaCodec AVC
  surface encoder and RTP/UDP sender on port 9005, with a GStreamer receiver
  utility; real Wi-Fi loss, decoded FPS, quality and end-to-end latency remain
  to be measured.
* Real-user calibration accuracy and sustained target hardware performance.
