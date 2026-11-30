import streamlit as st

st.set_page_config(page_title="Camera Settings", page_icon="⚙️", layout="wide")

from core import db
from core.auth import get_engine, require_login, show_image
from core.detector import draw_zone, grab_snapshot, resize_to, to_jpg

user = require_login(admin_only=True)
eng = get_engine()
cfg = db.get_camera()


def idx(options, value):
    return options.index(value) if value in options else 0


st.title("⚙️ Camera & Counting Settings")
left, right = st.columns(2)

with left:
    st.subheader("Camera")
    cfg["name"] = st.text_input("Camera name", cfg["name"])
    cfg["url"] = st.text_input("Camera link (RTSP)", cfg["url"], type="password",
                               help="Click the eye icon to see it. Stored only in your local database.")

    st.subheader("Counting line")
    axes = ["horizontal", "vertical"]
    cfg["axis"] = st.radio("Line direction", axes, index=idx(axes, cfg["axis"]), horizontal=True,
                           help="Horizontal: people walk up/down in the picture. Vertical: left/right.")
    cfg["line_pos"] = st.slider("Line position", 0.05, 0.95, float(cfg["line_pos"]), 0.01)
    cfg["band"] = st.slider("Dead-zone width", 0.0, 0.20, float(cfg["band"]), 0.01,
                            help="A person is counted when they pass fully through this zone. Wider = fewer false counts.")
    cfg["invert"] = st.checkbox("Swap IN / OUT", value=bool(cfg["invert"]))
    pts = ["head", "center"]
    cfg["track_point"] = st.selectbox("Point used to track a person", pts, index=idx(pts, cfg["track_point"]),
                                      help="Use 'center' if the camera looks straight down from above.")

    st.subheader("Detection & speed")
    cfg["conf"] = st.slider("Detection confidence", 0.10, 0.90, float(cfg["conf"]), 0.05)
    models = ["yolov8n.pt", "yolov8s.pt"]
    cfg["model"] = st.selectbox("Model", models, index=idx(models, cfg["model"]),
                                help="n = fastest, s = more accurate in groups (slower).")
    cfg["imgsz"] = st.select_slider("Detection size", [320, 416, 480, 640], value=int(cfg["imgsz"]))
    cfg["max_width"] = st.select_slider("Max frame width", [480, 640, 800, 960, 1280], value=int(cfg["max_width"]))
    cfg["cooldown"] = st.slider("Cooldown per person (sec)", 0.0, 5.0, float(cfg["cooldown"]), 0.1)

    if st.button("💾 Save settings", type="primary"):
        db.save_camera(cfg)
        eng.reload_config()
        st.success("Saved. Line and detection settings apply immediately.")

with right:
    st.subheader("Preview")
    if st.button("📷 Capture snapshot"):
        with st.spinner("Connecting to the camera..."):
            f = eng.latest_frame() if eng.running else grab_snapshot(cfg["url"])
        if f is None:
            st.error("Could not read a frame. Check the link and that the PC is on the camera's network.")
        else:
            st.session_state["snap"] = resize_to(f, int(cfg["max_width"]))
    snap = st.session_state.get("snap")
    if snap is not None:
        show_image(to_jpg(draw_zone(snap, cfg), 85))
        st.caption("Blue line = counting line, orange = dead zone, green arrow = direction counted as IN. "
                   "Move the sliders and the preview updates.")
    else:
        st.info("Click 'Capture snapshot', then place the line across the doorway.")
