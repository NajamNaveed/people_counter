import glob
import os

import streamlit as st

from core.ui import header, setup

setup("Camera Settings")

from core import db
from core.auth import get_engine, require_login, show_image
from core.detector import ROOT, draw_zone, grab_snapshot, resize_to, to_jpg

user = require_login(admin_only=True)
eng = get_engine()
cfg = db.get_camera()


def idx(options, value):
    return options.index(value) if value in options else 0


header("Camera Settings", "Connection, counting line and detection options")
left, right = st.columns(2)

with left:
    with st.container(border=True):
        st.subheader("Camera")
        cfg["name"] = st.text_input("Camera name", cfg["name"])
        cfg["url"] = st.text_input("Camera link (RTSP)", cfg["url"], type="password",
                                   help="Use the eye icon to reveal it. Stored only in your local database.")

    with st.container(border=True):
        st.subheader("Counting line")
        axes = ["horizontal", "vertical"]
        cfg["axis"] = st.radio("Line direction", axes, index=idx(axes, cfg["axis"]), horizontal=True,
                               help="Horizontal: people walk up or down in the picture. Vertical: left or right.")
        labels = (["Down (toward the bottom of the picture)", "Up (toward the top of the picture)"]
                  if cfg["axis"] == "horizontal" else
                  ["Right (toward the right of the picture)", "Left (toward the left of the picture)"])
        choice = st.radio("People entering the office move", labels, index=1 if cfg["invert"] else 0,
                          help="Pick the direction people walk when they come IN. The green arrow in the preview shows it.")
        cfg["invert"] = labels.index(choice) == 1
        cfg["line_pos"] = st.slider("Line position", 0.05, 0.95, float(cfg["line_pos"]), 0.01,
                                    help="Place it where a person is clearly visible BEFORE and AFTER the line. "
                                         "Do not put it right at the doorway: a person entering there is huge, cut "
                                         "off by the frame edge and blurred, so the counter first sees them after "
                                         "they are already through and never counts them in.")
        cfg["band"] = st.slider("Dead-zone width", 0.0, 0.20, float(cfg["band"]), 0.01,
                                help="A person is counted when they pass completely through this zone. Wider = fewer false counts.")
        pts = ["feet", "center", "head"]
        cfg["track_point"] = st.selectbox("Point used to track a person", pts, index=idx(pts, cfg["track_point"]),
                                          help="The red dot on each person in the preview is the point that decides "
                                               "which side of the line they are on. **Feet** is right when the camera "
                                               "looks down a corridor or room at an angle: a person walking away "
                                               "shrinks, so their head moves the wrong way and they never cross the "
                                               "line. **Center** is right when the camera looks straight down from "
                                               "the ceiling. **Head** only suits a camera far away, side-on.")
        if cfg["track_point"] == "head":
            st.warning("On this corridor camera a walking person's head changes height by about "
                       "**1 pixel in 100 frames**, so it never crosses the line: boxes appear but the "
                       "In/Out numbers stay at 0. Measured here - Feet counts, Head counts nothing.")
        cfg["roi"] = st.slider("Detection area", 0.30, 1.00, float(cfg["roi"]), 0.05,
                               help="Share of the picture (centred on the line) that is analysed. Smaller spends "
                                    "the same detection size on fewer pixels, so distant heads look bigger and are "
                                    "found more often. The yellow lines in the preview show the area; do not cut it "
                                    "so tight that people only appear after they have already crossed.")

    with st.container(border=True):
        st.subheader("Detection and speed")
        cfg["conf"] = st.slider("Counting confidence", 0.15, 0.90, float(cfg["conf"]), 0.05,
                                help="How sure the AI must be before it starts following a new person. The detector "
                                     "still uses weaker hits to keep an already-tracked person alive, so lowering "
                                     "this does not make people disappear. 0.25 to 0.35 suits most doors.")
        custom = sorted(
            [os.path.relpath(f, ROOT).replace("\\", "/") for f in glob.glob(os.path.join(ROOT, "models", "*.pt"))]
            + [os.path.relpath(d, ROOT).replace("\\", "/") for d in glob.glob(os.path.join(ROOT, "models", "*_openvino_model"))])
        models = ["yolov8n.pt", "yolov8s.pt"] + custom
        cfg["model"] = st.selectbox("Model", models, index=idx(models, cfg["model"]),
                                    help="n = fastest, s = more accurate but slower. Your own trained models and "
                                         "OpenVINO exports placed in the models/ folder appear here.")
        cfg["imgsz"] = st.select_slider("Detection size", [320, 416, 480, 640], value=int(cfg["imgsz"]),
                                        help="Larger finds smaller people but is slower. Measured on this PC with "
                                             "your camera: 320 = 10.4 FPS, 416 = 7.9, 480 = 6.0, 640 = 4.7. Tested "
                                             "against your corridor, 320 still finds a person anywhere in it (they "
                                             "are never smaller than about 110 pixels there), so 320 is the right "
                                             "value unless people cross much further away than the picture shows.")
        cfg["max_width"] = st.select_slider("Max frame width", [480, 640, 800, 960, 1280], value=int(cfg["max_width"]),
                                            help="Frames are shrunk to this width before anything else. The AI then "
                                                 "looks at only Detection-size pixels across the picture, so a value "
                                                 "well above it costs CPU without adding detail. Your camera sends "
                                                 "960 wide; 640 is enough.")
        cfg["cooldown"] = st.slider("Cooldown per person (sec)", 0.0, 5.0, float(cfg["cooldown"]), 0.1,
                                    help="Stops the same person being counted twice while standing on the line.")
        cfg["confirm"] = st.slider("Frames to confirm a crossing", 1, 6, int(cfg.get("confirm", 2)),
                                   help="How many frames in a row a person must be seen on the far side of the "
                                        "dead zone before they are counted. Higher ignores box jitter (a person "
                                        "jittering across the line is NOT counted), lower reacts faster. 2 to 3.")
        cfg["track_buffer"] = st.slider("Track memory (frames)", 10, 90, int(cfg["track_buffer"]), 5,
                                        help="How long a person who disappears for a moment is remembered. "
                                             "Higher keeps IDs stable in groups.")
        st.caption("All of these apply within a second, even while the camera is running. When one changes, "
                   "people being followed are re-detected from scratch, so expect a short gap in the counts.")

    if st.button("Save settings", type="primary"):
        db.save_camera(cfg)
        eng.reload_config()
        st.success("Settings saved.")

with right:
    with st.container(border=True):
        st.subheader("Preview")
        if st.button("Capture snapshot"):
            with st.spinner("Connecting to the camera..."):
                f = eng.latest_frame() if eng.running else grab_snapshot(cfg["url"])
            if f is None:
                st.error("Could not read a frame. Check the link and that this PC is on the camera's network.")
            else:
                st.session_state["snap"] = resize_to(f, int(cfg["max_width"]))
        snap = st.session_state.get("snap")
        if snap is not None:
            show_image(to_jpg(draw_zone(snap, cfg), 85))
            st.caption("Blue line: counting line. Orange: dead zone. Yellow: detection area. "
                       "Green arrow: direction counted as IN.")
        else:
            st.info("Capture a snapshot, then place the line where a person is clearly visible "
                    "on both sides of it - not right at a doorway edge.")