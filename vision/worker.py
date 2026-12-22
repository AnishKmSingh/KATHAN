"""Offline worker. Only the authenticated API queues jobs in the shared storage directory."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("YOLO_AUTOINSTALL", "false")

storage = Path(__file__).resolve().parents[1] / "storage"
queue = storage / "video-review"


def checked(job, key, suffix):
    base = (storage / "cases" / job["case"]).resolve()
    path = (storage / job[key]).resolve()
    if not base.is_relative_to((storage / "cases").resolve()) or not path.is_relative_to(base) or path.suffix.lower()!=suffix:
        raise ValueError("Invalid input")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=job[key+"_hash"]:
            raise ValueError("Input integrity mismatch")
    return path


def heartbeat():
    while True:
        (queue / "ready").touch()
        time.sleep(5)


def process(path):
    target = path.with_suffix(".json")
    def write(data):
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data), encoding="utf8")
        temp.replace(target)
    try:
        job = json.loads(path.read_text(encoding="utf8"))
        last = -1
        def progress(n):
            nonlocal last
            if last!=n:
                write({"progress": n})
                last = n
        progress(0)
        video = checked(job,"video",".mp4")
        photo = checked(job,"photo",".jpg") if job["photo"] else None
        result = detect.analyse(video,photo,progress)
        write({"progress":100, **result})
    except Exception as exc:
        print("Analysis failed",type(exc).__name__,flush=True)
        write({"error":"Analysis failed. Check the original files, model installation and video length."})
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    queue.mkdir(exist_ok=True,parents=True)
    import socket
    latch = socket.socket()
    import errno
    try:
        latch.bind(("127.0.0.1", 49863))
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) != 10048:
            raise
        ready = queue / "ready"
        if ready.exists() and time.time() - ready.stat().st_mtime < 45:
            print("KATHAN video worker is already running. Open Evidence > Local anomaly review.")
            raise SystemExit(0)
        raise SystemExit("Port 49863 is busy and no recent worker heartbeat was found. "
                         "If the worker is starting, wait a minute and retry.") from None
    import detect
    detect.load()
    threading.Thread(target=heartbeat,daemon=True).start()
    print("Video review ready",detect.DEVICE,flush=True)
    while True:
        for output in queue.glob("*.json"):
            if time.time()-output.stat().st_mtime>900:
                output.unlink(missing_ok=True)
        for request in queue.glob("*.job"):
            if time.time()-request.stat().st_mtime > 3600:
                request.unlink(missing_ok=True)
            else:
                process(request)
        time.sleep(1)
