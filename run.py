"""Launcher: starts the local server on 127.0.0.1:5004 and opens the browser.
Run directly (python run.py) or via run.bat on Windows (background, no
console window to babysit). Stop with stop.bat / python stop.py.
"""
import os
import sys
import threading
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from app.main import app, DATA_DIR  # noqa: E402


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "server.pid"), "w") as f:
        f.write(str(os.getpid()))
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open("http://127.0.0.1:5004")).start()
    print("Personal File Brain: http://127.0.0.1:5004  (local only)")
    app.run(host="127.0.0.1", port=5004, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
