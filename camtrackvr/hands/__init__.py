"""Hand tracking on the PC, feeding the Monado Phone HMD driver.

The phone only captures and sends JPEG frames. MediaPipe runs here, and the
result is published as the same UDP packet the phone used to send, so the
Monado driver needs no changes:

    phone (JPEG/UDP 5505) -> camtrackvr.hands -> UDP 5504 -> monado-service
"""
