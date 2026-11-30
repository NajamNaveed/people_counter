"""SQLite storage: users, camera settings, batches, events (all built into Python)."""
import hashlib
import hmac
import json
import os
import sqlite3
from datetime import datetime

DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "counter.db"
)

DEFAULT_SETTINGS = {
    "axis": "horizontal",     # "horizontal" line: people walk up/down in the picture
    "line_pos": 0.5,          # 0-1, position of the line in the frame
    "band": 0.04,             # half-width of the dead zone around the line
    "invert": False,          # swap IN / OUT
    "track_point": "head",    # "head" or "center"
    "conf": 0.40,             # detection confidence
    "model": "yolov8n.pt",    # n = fastest, s = more accurate
    "imgsz": 480,             # detection size (smaller = faster)
    "max_width": 640,         # frames are shrunk to this width before detection
    "cooldown": 1.0,          # seconds before the same person can be counted again
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'viewer',
  created_at TEXT);
CREATE TABLE IF NOT EXISTS cameras(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, url TEXT, settings TEXT);
CREATE TABLE IF NOT EXISTS batches(
  id INTEGER PRIMARY KEY AUTOINCREMENT, camera_id INTEGER,
  started_at TEXT, ended_at TEXT, initial_inside INTEGER DEFAULT 0,
  total_in INTEGER DEFAULT 0, total_out INTEGER DEFAULT 0,
  peak INTEGER DEFAULT 0, started_by INTEGER);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id INTEGER,
  ts TEXT, direction TEXT, track_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_events_batch ON events(batch_id);
"""


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _run(sql, args=()):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
        cur = c.execute(sql, args)
        rows = cur.fetchall()
        c.commit()
        return rows, cur.lastrowid
    finally:
        c.close()


def init():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.executescript(SCHEMA)
    c.commit()
    c.close()
    if not _run("SELECT 1 FROM cameras")[0]:
        _run("INSERT INTO cameras(name,url,settings) VALUES(?,?,?)",
             ("Main door", "", json.dumps(DEFAULT_SETTINGS)))
    _close_dangling()


def _close_dangling():
    """If the app crashed mid-batch, close that batch using its saved events."""
    for b in _run("SELECT id, initial_inside FROM batches WHERE ended_at IS NULL")[0]:
        ev = _run("SELECT direction, ts FROM events WHERE batch_id=? ORDER BY id", (b["id"],))[0]
        ins = sum(e["direction"] == "IN" for e in ev)
        inside = peak = b["initial_inside"] or 0
        for e in ev:
            inside += 1 if e["direction"] == "IN" else -1
            peak = max(peak, inside)
        end = ev[-1]["ts"] if ev else _now()
        _run("UPDATE batches SET ended_at=?, total_in=?, total_out=?, peak=? WHERE id=?",
             (end, ins, len(ev) - ins, peak, b["id"]))


# ---------------- users ----------------
def _hash(pw, salt=None):
    salt = salt or os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${h}"


def _check(pw, stored):
    salt = stored.split("$")[0]
    return hmac.compare_digest(_hash(pw, salt), stored)


def user_count():
    return _run("SELECT COUNT(*) AS n FROM users")[0][0]["n"]


def create_user(username, password, role="viewer"):
    try:
        _run("INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?)",
             (username, _hash(password), role, _now()))
        return True
    except sqlite3.IntegrityError:
        return False


def verify_user(username, password):
    rows = _run("SELECT * FROM users WHERE username=?", (username,))[0]
    if rows and _check(password, rows[0]["password_hash"]):
        r = rows[0]
        return {"id": r["id"], "username": r["username"], "role": r["role"]}
    return None


def list_users():
    return [dict(r) for r in _run("SELECT id, username, role, created_at FROM users ORDER BY id")[0]]


def set_password(username, password):
    _run("UPDATE users SET password_hash=? WHERE username=?", (_hash(password), username))


def delete_user(username):
    _run("DELETE FROM users WHERE username=?", (username,))


# ---------------- camera ----------------
def get_camera():
    r = _run("SELECT * FROM cameras ORDER BY id LIMIT 1")[0][0]
    cfg = {**DEFAULT_SETTINGS, **json.loads(r["settings"] or "{}")}
    cfg.update(id=r["id"], name=r["name"], url=r["url"])
    return cfg


def save_camera(cfg):
    s = {k: cfg[k] for k in DEFAULT_SETTINGS}
    _run("UPDATE cameras SET name=?, url=?, settings=? WHERE id=?",
         (cfg["name"], cfg["url"], json.dumps(s), cfg["id"]))


# ---------------- batches / events ----------------
def start_batch(camera_id, user_id, initial_inside=0):
    return _run("INSERT INTO batches(camera_id,started_at,started_by,initial_inside) VALUES(?,?,?,?)",
                (camera_id, _now(), user_id, initial_inside))[1]


def end_batch(batch_id, total_in, total_out, peak):
    _run("UPDATE batches SET ended_at=?, total_in=?, total_out=?, peak=? WHERE id=?",
         (_now(), total_in, total_out, peak, batch_id))


def add_event(batch_id, direction, track_id):
    _run("INSERT INTO events(batch_id,ts,direction,track_id) VALUES(?,?,?,?)",
         (batch_id, _now(), direction, track_id))


def list_batches():
    return [dict(r) for r in _run(
        "SELECT b.*, COALESCE(u.username,'?') AS started_by_name FROM batches b "
        "LEFT JOIN users u ON u.id=b.started_by ORDER BY b.id DESC")[0]]


def get_events(batch_id):
    return [dict(r) for r in _run(
        "SELECT ts, direction, track_id FROM events WHERE batch_id=? ORDER BY id", (batch_id,))[0]]


def delete_batch(batch_id):
    _run("DELETE FROM events WHERE batch_id=?", (batch_id,))
    _run("DELETE FROM batches WHERE id=?", (batch_id,))
