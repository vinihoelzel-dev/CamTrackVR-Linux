@echo off
cd /d "%~dp0"
py -3.11 -m camtrackvr.steamvr.bridge %*
