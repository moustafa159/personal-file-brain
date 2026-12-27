"""Stop the background Personal File Brain server via its PID file."""
import os
import signal
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
pid_file = os.path.join(os.environ.get("PFB_DATA_DIR", os.path.join(ROOT, "data")),
                        "server.pid")
try:
    pid = int(open(pid_file).read().strip())
except Exception:
    print("Personal File Brain does not appear to be running (no PID file).")
    sys.exit(0)
try:
    if sys.platform.startswith("win"):
        import subprocess
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True)
    else:
        os.kill(pid, signal.SIGTERM)
    print(f"Stopped Personal File Brain (PID {pid}).")
except Exception as e:
    print("Could not stop server:", e)
try:
    os.remove(pid_file)
except OSError:
    pass
