"""
Fast counting engine. Two background threads:
  reader   : reads the camera non-stop and keeps ONLY the newest frame (no lag / stale frames)
  detector : YOLO person detection + ByteTrack tracking + zone-crossing counting
"""
import os

# RTSP over TCP + low-latency flags. Must be set before cv2 is imported.
os.environ.setdefault(
    "OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay"
)

import threading
import time
from collections import deque
from datetime import datetime

import cv2

from core import db


# ---------------- helpers ----------------
def to_jpg(frame, quality=70):
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes()


def resize_to(frame, max_w):
    h, w = frame.shape[:2]
    if w > max_w:
        frame = cv2.resize(frame, (int(max_w), int(h * max_w / w)))
    return frame


def draw_zone(frame, cfg):
    """Return a copy of the frame with the counting line, dead zone and IN arrow drawn."""
    frame = frame.copy()
    h, w = frame.shape[:2]
    vertical = cfg["axis"] == "vertical"
    dim = w if vertical else h
    line, band = int(dim * cfg["line_pos"]), int(dim * cfg["band"])
    ov = frame.copy()
    if vertical:
        cv2.rectangle(ov, (line - band, 0), (line + band, h), (255, 140, 0), -1)
    else:
        cv2.rectangle(ov, (0, line - band), (w, line + band), (255, 140, 0), -1)
    cv2.addWeighted(ov, 0.25, frame, 0.75, 0, frame)
    d = -1 if cfg["invert"] else 1
    if vertical:
        cv2.line(frame, (line, 0), (line, h), (255, 0, 0), 2)
        p1, p2 = (line - d * 45, 40), (line + d * 45, 40)
    else:
        cv2.line(frame, (0, line), (w, line), (255, 0, 0), 2)
        p1, p2 = (40, line - d * 45), (40, line + d * 45)
    cv2.arrowedLine(frame, p1, p2, (0, 200, 0), 3, tipLength=0.4)
    cv2.putText(frame, "IN", (p2[0] + 10, p2[1] + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 0), 2)
    return frame


def grab_snapshot(url, tries=15):
    """Open the camera briefly and return one fresh frame (or None)."""
    if not url:
        return None
    cap = cv2.VideoCapture(url)
    frame = None
    for _ in range(tries):  # read several to flush any buffered old frames
        ok, f = cap.read()
        if ok:
            frame = f
    cap.release()
    return frame


# ---------------- engine ----------------
class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []
        self.cfg = db.get_camera()
        self.running = False
        self.status = "stopped"
        self.error = ""
        self.raw, self.raw_id = None, 0
        self.jpg = None
        self.fps = 0.0
        self.batch_id = None
        self.initial = 0
        self.n_in = self.n_out = self.peak = 0
        self.events = deque(maxlen=15)
        self.tracks = {}

    # ----- control -----
    def reload_config(self):
        self.cfg = db.get_camera()   # line/conf/etc. apply live; URL & model are re-opened automatically

    def start(self):
        if self.running:
            return
        self.cfg = db.get_camera()
        ev = threading.Event()
        self._stop = ev
        self.running, self.status, self.error = True, "connecting...", ""
        self.raw, self.jpg, self.tracks = None, None, {}
        self._threads = [
            threading.Thread(target=self._read_loop, args=(ev,), daemon=True),
            threading.Thread(target=self._detect_loop, args=(ev,), daemon=True),
        ]
        for t in self._threads:
            t.start()

    def stop(self):
        self._stop.set()
        for t in self._threads:
            t.join(timeout=3)
        self._threads = []
        self.running, self.status = False, "stopped"

    def _reset_counters(self, initial=0):
        self.n_in = self.n_out = 0
        self.initial = self.peak = int(initial)
        self.events.clear()

    def start_preview(self):
        self._reset_counters(0)
        self.start()

    def start_batch(self, user_id, initial=0):
        if self.batch_id:
            return
        self.cfg = db.get_camera()
        self._reset_counters(initial)
        self.batch_id = db.start_batch(self.cfg["id"], user_id, int(initial))
        self.start()

    def stop_batch(self):
        self.stop()
        if self.batch_id:
            db.end_batch(self.batch_id, self.n_in, self.n_out, self.peak)
            self.batch_id = None

    # ----- data for the UI -----
    def state(self):
        with self.lock:
            return dict(
                running=self.running, status=self.status, error=self.error, fps=self.fps,
                jpg=self.jpg, n_in=self.n_in, n_out=self.n_out, peak=self.peak,
                inside=self.initial + self.n_in - self.n_out,
                events=list(self.events), batch_id=self.batch_id,
            )

    def latest_frame(self):
        with self.lock:
            return None if self.raw is None else self.raw.copy()

    # ----- counting logic -----
    def _register(self, direction, tid):
        with self.lock:
            if direction == "IN":
                self.n_in += 1
            else:
                self.n_out += 1
            self.peak = max(self.peak, self.initial + self.n_in - self.n_out)
            self.events.appendleft((datetime.now().strftime("%H:%M:%S"), direction, tid))
        if self.batch_id:
            db.add_event(self.batch_id, direction, tid)

    def _update_track(self, tid, v, line, band, now, cfg):
        """Count a person once when they move from one side of the dead zone to the other."""
        side = "A" if v < line - band else "B" if v > line + band else None
        t = self.tracks.setdefault(tid, {"side": None, "last": -1e9, "seen": now})
        t["seen"] = now
        if side and t["side"] and side != t["side"] and now - t["last"] >= cfg["cooldown"]:
            entering = (side == "B") != bool(cfg["invert"])
            self._register("IN" if entering else "OUT", tid)
            t["last"] = now
        if side:
            t["side"] = side

    # ----- threads -----
    def _read_loop(self, ev):
        cap, url = None, None
        while not ev.is_set():
            if cap is None or url != self.cfg["url"]:
                if cap is not None:
                    cap.release()
                    cap = None
                url = self.cfg["url"]
                if not url:
                    self.status = "no camera link set"
                    time.sleep(1)
                    continue
                cap = cv2.VideoCapture(url)
            ok, frame = cap.read()
            if ev.is_set():
                break
            if not ok:
                self.status = "camera lost, reconnecting..."
                cap.release()
                cap, url = None, None
                time.sleep(2)
                continue
            with self.lock:
                self.raw, self.raw_id = frame, self.raw_id + 1
        if cap is not None:
            cap.release()

    def _detect_loop(self, ev):
        from ultralytics import YOLO   # imported here so the login page opens fast

        model = name = None
        last_id, frames, t_prev = -1, 0, time.time()
        while not ev.is_set():
            try:
                cfg = self.cfg
                if name != cfg["model"]:
                    self.status = "loading model..."
                    model, name = YOLO(cfg["model"]), cfg["model"]
                with self.lock:
                    raw, fid = self.raw, self.raw_id
                if raw is None or fid == last_id:      # no new frame yet
                    time.sleep(0.005)
                    continue
                last_id = fid

                frame = resize_to(raw, int(cfg["max_width"]))
                h, w = frame.shape[:2]
                vertical = cfg["axis"] == "vertical"
                dim = w if vertical else h
                line, band = dim * cfg["line_pos"], dim * cfg["band"]

                res = model.track(frame, persist=True, classes=[0], conf=cfg["conf"],
                                  imgsz=int(cfg["imgsz"]), tracker="bytetrack.yaml",
                                  verbose=False)[0]
                out = draw_zone(frame, cfg)
                now = time.time()
                if res.boxes is not None and res.boxes.id is not None:
                    boxes = res.boxes.xyxy.cpu().numpy()
                    for (x1, y1, x2, y2), tid in zip(boxes, res.boxes.id.int().cpu().tolist()):
                        px = (x1 + x2) / 2
                        py = y1 + 0.15 * (y2 - y1) if cfg["track_point"] == "head" else (y1 + y2) / 2
                        self._update_track(tid, px if vertical else py, line, band, now, cfg)
                        cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), (0, 255, 0), 2)
                        cv2.circle(out, (int(px), int(py)), 5, (0, 0, 255), -1)
                        cv2.putText(out, f"#{tid}", (int(x1), int(y1) - 6),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

                frames += 1
                if frames % 100 == 0:   # forget people who left the picture
                    self.tracks = {k: v for k, v in self.tracks.items() if now - v["seen"] < 5}

                jpg = to_jpg(out)
                dt, t_prev = time.time() - t_prev, time.time()
                with self.lock:
                    self.jpg = jpg
                    if dt > 0:
                        self.fps = 0.9 * self.fps + 0.1 / dt
                self.status, self.error = "live", ""
            except Exception as e:   # keep running, show the problem on the dashboard
                self.error = f"{type(e).__name__}: {e}"
                time.sleep(1)
