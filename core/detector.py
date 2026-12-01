"""
Counting engine. Two background threads:
  reader   : reads the camera non-stop and keeps ONLY the newest frame (no lag / stale frames)
  detector : person detection + tracking + line-crossing counting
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def model_path(name):
    """'yolov8n.pt' downloads automatically; 'models/best.pt' loads from the project folder."""
    p = os.path.join(ROOT, name)
    return p if os.path.exists(p) else name


def tracker_yaml(cfg):
    """Write the tracker settings. Confidence is also the threshold for starting a NEW person,
    while weaker detections are still used to keep already-tracked people alive."""
    path = os.path.join(ROOT, "data", "tracker.yaml")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conf = max(float(cfg["conf"]), 0.15)
    low = max(0.1, conf * 0.5)   # a 0.1 box is allowed to drag a real track across the line, so scale it with conf
    with open(path, "w") as f:
        f.write(
            "tracker_type: bytetrack\n"
            f"track_high_thresh: {conf}\n"
            f"track_low_thresh: {low:.3f}\n"
            f"new_track_thresh: {conf}\n"
            f"track_buffer: {int(cfg['track_buffer'])}\n"
            "match_thresh: 0.8\n"
            "fuse_score: True\n"
        )
    return path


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
    """Copy of the frame with the counting line, dead zone, detection area and IN arrow drawn."""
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

    roi = float(cfg.get("roi", 1.0))
    if roi < 0.999:                                   # edges of the analysed area
        half = dim * roi / 2
        for e in (int(max(0, line - half)), int(min(dim, line + half))):
            if vertical:
                cv2.line(frame, (e, 0), (e, h), (0, 200, 255), 1)
            else:
                cv2.line(frame, (0, e), (w, e), (0, 200, 255), 1)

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


def track_frame(model, frame, cfg, tracker, persist=True):
    """Detect + track people inside the detection area only.
    Returns [(id, x1, y1, x2, y2)] in full-frame pixels; id is None for a person the detector
    found but the tracker has not accepted yet, so the picture still shows them."""
    h, w = frame.shape[:2]
    vertical = cfg["axis"] == "vertical"
    dim = w if vertical else h
    centre, half = dim * cfg["line_pos"], dim * float(cfg["roi"]) / 2
    a, b = int(max(0, centre - half)), int(min(dim, centre + half))
    crop = (frame[:, a:b] if vertical else frame[a:b, :]).copy()
    res = model.track(crop, persist=persist, classes=[0], conf=0.1, imgsz=int(cfg["imgsz"]),
                      tracker=tracker, verbose=False)[0]
    out = []
    if res.boxes is None or len(res.boxes) == 0:
        return out
    boxes = res.boxes.xyxy.cpu().numpy()
    ids = (res.boxes.id.int().cpu().tolist() if res.boxes.id is not None else [None] * len(boxes))
    for (x1, y1, x2, y2), tid in zip(boxes, ids):
        if vertical:
            x1, x2 = x1 + a, x2 + a
        else:
            y1, y2 = y1 + a, y2 + a
        out.append((tid, x1, y1, x2, y2))
    return out


def track_point(x1, y1, x2, y2, cfg):
    """The one pixel that decides which side of the line a person is on.

    'head' is wrong for a camera looking down a corridor: a person walking away shrinks toward
    the vanishing point, so their head can stay on the same side of the line for the whole walk
    and they are never counted. The feet slide steadily along the floor in the direction of
    travel, which is what a line crossing actually needs.
    """
    px = (x1 + x2) / 2
    pt = cfg["track_point"]
    if pt == "head":
        py = y1 + 0.15 * (y2 - y1)
    elif pt == "feet":
        py = y2 - 0.05 * (y2 - y1)   # inset a little, so a long floor shadow cannot drag the point back
    else:
        py = (y1 + y2) / 2
    return px, py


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
        self.cam_fps = 0.0                 # what the camera really sends, so a slow picture is not read as a dead camera
        self.batch_id, self.batch_name = None, ""
        self.track_inside = False
        self.initial = 0
        self.n_in = self.n_out = self.peak = self.at_door = self.drops = 0
        self.seen = self.tracked = self.resets = 0
        self.events = deque(maxlen=15)
        self.tracks = {}
        self.model = None                  # kept across stop/start: reloading a model costs seconds
        self.model_name = None
        self.tracker_key = None
        self.tracker = None

    # ----- control -----
    def reload_config(self):
        self.cfg = db.get_camera()   # line/zone settings apply live; model & tracker settings on next start

    def start(self):
        if self.running:
            return
        self.cfg = db.get_camera()
        ev = threading.Event()
        self._stop = ev
        self.running, self.status, self.error = True, "connecting...", ""
        with self.lock:                 # the detect thread is not running yet, but the UI thread may be reading
            self.raw, self.jpg, self.tracks, self.cam_fps = None, None, {}, 0.0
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
        self.n_in = self.n_out = self.at_door = self.drops = 0
        self.seen = self.tracked = self.resets = 0
        self.initial = self.peak = int(initial)
        self.events.clear()

    def start_preview(self, track_inside=False):
        self.track_inside = bool(track_inside)
        self._reset_counters(0)
        self.start()

    def start_batch(self, user_id, name="", initial=0, track_inside=False):
        if self.batch_id:
            return
        self.cfg = db.get_camera()
        self.track_inside = bool(track_inside)
        self._reset_counters(initial if track_inside else 0)
        self.batch_id, self.batch_name = db.start_batch(
            self.cfg["id"], user_id, name, self.initial, self.track_inside)
        self.start()

    def stop_batch(self):
        self.stop()
        if self.batch_id:
            db.end_batch(self.batch_id, self.n_in, self.n_out, self.peak if self.track_inside else 0)
            self.batch_id, self.batch_name = None, ""

    # ----- data for the UI -----
    def state(self):
        with self.lock:
            return dict(
                running=self.running, status=self.status, error=self.error, fps=self.fps,
                cam_fps=self.cam_fps, jpg=self.jpg, n_in=self.n_in, n_out=self.n_out, peak=self.peak,
                inside=self.initial + self.n_in - self.n_out, at_door=self.at_door,
                drops=self.drops, seen=self.seen, tracked=self.tracked, resets=self.resets,
                track_inside=self.track_inside, events=list(self.events),
                batch_id=self.batch_id, batch_name=self.batch_name,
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
            if self.track_inside:
                self.peak = max(self.peak, self.initial + self.n_in - self.n_out)
            self.events.appendleft(
                (datetime.now().strftime("%I:%M:%S %p").lstrip("0"), direction, tid))
        if self.batch_id:
            db.add_event(self.batch_id, direction, tid)

    def _update_track(self, tid, v, line, band, now, cfg):
        """Count a person once when they move from one side of the dead zone to the other.

        Three rules that the old version got wrong and that decide whether an entry is ever seen:
        a first sighting inside the dead zone has NO side (guessing one turned missed entries into
        phantom exits), a side must hold for several frames before it counts (box jitter is larger
        than the dead zone), and a count blocked by the cooldown leaves the side alone so the
        crossing is retried instead of lost forever.
        """
        t = self.tracks.get(tid)
        if t is None:
            t = self.tracks[tid] = {"side": None, "cand": None, "run": 0, "last": -1e9, "seen": now}
        t["seen"] = now
        side = "A" if v < line - band else "B" if v > line + band else None
        if side is None:                       # standing in the dead zone: wait, keep every memory
            return
        if t["side"] is None:                  # first firm sighting: remember the side, nothing to count yet
            t["side"] = side
            return
        if side == t["side"]:
            t["cand"], t["run"] = None, 0
            return
        if t["cand"] == side:
            t["run"] += 1
        else:
            t["cand"], t["run"] = side, 1
        if t["run"] < max(1, int(cfg["confirm"])):
            return
        if now - t["last"] < cfg["cooldown"]:
            return                             # too soon: the next frame retries the same crossing
        entering = (side == "B") != bool(cfg["invert"])
        self._register("IN" if entering else "OUT", tid)
        t["last"] = now
        t["side"], t["cand"], t["run"] = side, None, 0

    # ----- threads -----
    def _read_loop(self, ev):
        cap, url = None, None
        t_prev = time.time()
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
                if url.lower().startswith(("rtsp://", "rtmp://", "http")):
                    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # hold one frame, not a second of queued video
                else:
                    cap = cv2.VideoCapture(int(url) if url.isdigit() else url)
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
                t = time.time()
                if t > t_prev:
                    self.cam_fps = 0.9 * self.cam_fps + 0.1 / (t - t_prev)
                t_prev = t
        if cap is not None:
            cap.release()

    def _detect_loop(self, ev):
        import numpy as np
        from ultralytics import YOLO   # imported here so the login page opens fast

        last_id, frames, t_prev = -1, 0, time.time()
        geo = None
        while not ev.is_set():
            try:
                cfg = self.cfg
                if self.model_name != cfg["model"]:      # heavy: seconds on a CPU, so only when it really changed
                    self.status = "loading model..."
                    self.model = YOLO(model_path(cfg["model"]), task="detect")
                    self.model(np.zeros((64, 64, 3), np.uint8), verbose=False)  # the first call is slow
                    self.model_name, self.tracker_key = cfg["model"], None
                tkey = (round(float(cfg["conf"]), 3), int(cfg["track_buffer"]))
                if self.tracker_key != tkey:             # cheap: rewrite the tracker file and start clean
                    self.tracker, self.tracker_key, geo = tracker_yaml(cfg), tkey, None
                with self.lock:
                    raw, fid = self.raw, self.raw_id
                if raw is None or fid == last_id:      # no new frame yet
                    time.sleep(0.005)
                    continue
                if last_id >= 0:
                    self.drops += fid - last_id - 1    # frames the camera sent but we could not analyse
                last_id = fid

                frame = resize_to(raw, int(cfg["max_width"]))
                h, w = frame.shape[:2]
                vertical = cfg["axis"] == "vertical"
                dim = w if vertical else h
                line, band = dim * cfg["line_pos"], dim * cfg["band"]

                # moving the crop or the scale leaves every box the tracker remembers in the old pixels
                g = (vertical, round(float(cfg["line_pos"]), 4), round(float(cfg["roi"]), 4), int(cfg["max_width"]))
                fresh, geo = g != geo, g
                dets = track_frame(self.model, frame, cfg, self.tracker, persist=not fresh)
                if fresh:
                    self.tracks = {}
                    self.resets += 1
                out = draw_zone(frame, cfg)
                now, at_door = time.time(), 0
                for tid, x1, y1, x2, y2 in dets:
                    px, py = track_point(x1, y1, x2, y2, cfg)
                    v = px if vertical else py
                    if tid is not None:
                        self._update_track(tid, v, line, band, now, cfg)
                        at_door += abs(v - line) <= band
                    col = (0, 255, 0) if tid is not None else (0, 160, 255)   # orange = seen, not tracked
                    cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), col, 2)
                    cv2.circle(out, (int(px), int(py)), 5, (0, 0, 255), -1)
                    cv2.putText(out, f"#{tid}" if tid is not None else "?", (int(x1), int(y1) - 6),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
                self.seen, self.tracked = len(dets), sum(1 for d in dets if d[0] is not None)

                frames += 1
                if frames % 15 == 0:   # outlive the tracker, which may hand the same id back after
                    # track_buffer frames; forgetting earlier would silently drop that person's crossing
                    mem = min(30.0, max(6.0, 2.5 * int(cfg["track_buffer"]) / max(self.fps, 1.0)))
                    self.tracks = {k: t for k, t in self.tracks.items() if now - t["seen"] < mem}

                jpg = to_jpg(out)
                dt, t_prev = time.time() - t_prev, time.time()
                with self.lock:
                    self.jpg, self.at_door = jpg, int(at_door)
                    if dt > 0:
                        self.fps = 0.9 * self.fps + 0.1 / dt
                self.status, self.error = "live", ""
            except Exception as e:   # keep running, show the problem on the dashboard
                self.error = f"{type(e).__name__}: {e}"
                time.sleep(1)


# ---------------- offline testing on recorded clips ----------------
class _ClipCounter:
    """Offline counter that reuses the exact crossing logic of the live Engine."""
    _update_track = Engine._update_track

    def __init__(self):
        self.tracks, self.events, self.t = {}, [], 0.0

    def _register(self, direction, tid):
        self.events.append((round(self.t, 2), direction, tid))


def run_clip(path, cfg, progress=None):
    """Run detect + track + count on a video file as fast as possible (not real-time).
    Returns detected events [(seconds, 'IN'|'OUT', person_id)] and clip info."""
    from ultralytics import YOLO

    model = YOLO(model_path(cfg["model"]), task="detect")
    tracker = tracker_yaml(cfg)
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    cc, i, t0 = _ClipCounter(), 0, time.time()
    vertical = cfg["axis"] == "vertical"
    while True:
        ok, raw = cap.read()
        if not ok:
            break
        i += 1
        cc.t = i / fps                      # video time, so the cooldown behaves like live
        frame = resize_to(raw, int(cfg["max_width"]))
        h, w = frame.shape[:2]
        dim = w if vertical else h
        line, band = dim * cfg["line_pos"], dim * cfg["band"]
        for tid, x1, y1, x2, y2 in track_frame(model, frame, cfg, tracker):
            if tid is None:
                continue
            px, py = track_point(x1, y1, x2, y2, cfg)
            cc._update_track(tid, px if vertical else py, line, band, cc.t, cfg)
        if progress and i % 5 == 0:
            progress(min(i / total, 1.0))
    cap.release()
    return {"events": cc.events, "seconds": i / fps, "frames": i,
            "proc_fps": i / max(time.time() - t0, 1e-6)}


def parse_truth(text):
    """Lines like '12.5 IN' -> [(12.5, 'IN'), ...]. Bad lines are ignored."""
    out = []
    for line in text.splitlines():
        p = line.split()
        if len(p) == 2 and p[1].upper() in ("IN", "OUT"):
            try:
                out.append((float(p[0]), p[1].upper()))
            except ValueError:
                pass
    return sorted(out)


def score_events(detected, truth, tol=2.0):
    """Match each real crossing to at most one detected crossing (same direction, within tol sec)."""
    used, tp = set(), 0
    for t, d in truth:
        best, best_dt = None, None
        for k, (dt, dd, _) in enumerate(detected):
            if k in used or dd != d or abs(dt - t) > tol:
                continue
            if best is None or abs(dt - t) < best_dt:
                best, best_dt = k, abs(dt - t)
        if best is not None:
            used.add(best)
            tp += 1
    fp, fn = len(detected) - tp, len(truth) - tp
    prec = tp / (tp + fp) if detected else 0.0
    rec = tp / (tp + fn) if truth else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": prec, "recall": rec, "f1": f1}