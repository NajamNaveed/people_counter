import pandas as pd
import streamlit as st

st.set_page_config(page_title="Dashboard", page_icon="📹", layout="wide")

from core import db
from core.auth import get_engine, require_login, show_image

user = require_login()
eng = get_engine()
cfg = db.get_camera()
s = eng.state()

st.title("📹 Live Dashboard")

if user["role"] == "admin":
    initial = 0
    if not s["batch_id"]:
        initial = st.number_input("People already inside the office when the batch starts",
                                  min_value=0, value=0, step=1)
    c1, c2, _ = st.columns([1, 1, 3])
    if s["batch_id"]:
        if c1.button("■ Stop batch", type="primary"):
            with st.spinner("Saving batch..."):
                eng.stop_batch()
            st.rerun()
    else:
        if c1.button("▶ Start batch", type="primary"):
            if not cfg["url"]:
                st.error("Set the camera link in Camera Settings first.")
            else:
                eng.start_batch(user["id"], initial)
                st.rerun()
        if s["running"]:
            if c2.button("■ Stop test"):
                eng.stop()
                st.rerun()
        elif c2.button("🧪 Test (not saved)"):
            if not cfg["url"]:
                st.error("Set the camera link in Camera Settings first.")
            else:
                eng.start_preview()
                st.rerun()
else:
    st.caption("Viewer mode: you can watch and read history. Only admins start/stop batches.")


@st.fragment(run_every=0.3 if s["running"] else None)
def live():
    s = eng.state()
    m = st.columns(5)
    m[0].metric("IN", s["n_in"])
    m[1].metric("OUT", s["n_out"])
    m[2].metric("INSIDE", s["inside"])
    m[3].metric("Peak inside", s["peak"])
    m[4].metric("Speed (FPS)", f"{s['fps']:.1f}")
    mode = f"recording batch #{s['batch_id']}" if s["batch_id"] else ("test mode, not saved" if s["running"] else "idle")
    st.caption(f"Status: **{s['status']}** · {mode}")
    if s["error"]:
        st.error(s["error"])
    if s["jpg"]:
        show_image(s["jpg"])
    elif s["running"]:
        st.info("Connecting to the camera...")
    else:
        st.info("Camera is stopped. Start a batch or a test.")
    if s["events"]:
        st.subheader("Latest crossings")
        st.dataframe(pd.DataFrame(s["events"], columns=["Time", "Direction", "Person #"]),
                     hide_index=True)


live()
