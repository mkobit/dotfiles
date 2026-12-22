#!/bin/sh
set -eu

rm -f /tmp/.X99-lock /tmp/.X11-unix/X99
Xvfb :99 -screen 0 "${XVFB_SCREEN:-1920x1080x24}" -listen tcp -ac &
sleep 1
DISPLAY=:99 fluxbox &
sleep 1
x11vnc -display :99 -forever -shared -rfbport 5900 -nopw &
exec websockify --web /usr/share/novnc 6080 localhost:5900
