#!/bin/bash
# Double-click this file to open the Reels console.
# It starts the pipeline's little web server and opens your browser at it.
# Close the Terminal window that appears when you're finished for the day.

cd "$(dirname "$0")" || exit 1

PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "The reels tools aren't installed in this folder yet."
  echo "Open Terminal and run:  bash \"$(pwd)/reels/setup.sh\""
  echo
  read -r -p "Press return to close."
  exit 1
fi

PORT=8777
URL="http://127.0.0.1:$PORT"

clear
echo "Reels console"
echo "============="
echo
echo "Opening $URL in your browser."
echo
echo "Leave this window open while you work."
echo "To stop, close this window or press Control-C."
echo

# Open the browser once the server is actually answering.
( for _ in $(seq 1 40); do
    if curl -s -o /dev/null "$URL" 2>/dev/null; then open "$URL"; break; fi
    sleep 0.5
  done ) &

exec "$PY" -m reels.web
