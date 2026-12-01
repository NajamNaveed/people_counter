import pandas as pd
import streamlit as st

from core.ui import badge, header, setup

setup("Live Monitoring")

from core import db
from core.auth import get_engine, require_login, show_image

user = require_login()
eng = get_engine()
cfg = db.get_camera()
s = eng.state()

header("Live Monitoring", f"Camera: {cfg['name']}")

if cfg["track_point"] == "head":
    st.warning("**Counting point is set to Head.** On this camera a person's head moves almost "
               "nothing up and down the picture while they walk, so it never crosses the line and "
               "**nothing gets counted** (boxes appear, numbers stay at 0). Set it to **Feet** in "
               "Camera Settings.")

show_door = st.checkbox("Show people at the door", key="opt_door",
                        help="Adds a live counter of how many people are standing in the door zone right now.")

if user["role"] == "admin":
    if s["batch_id"]:
        if st.button("Stop batch", type="primary"):
            with st.spinner("Saving batch..."):
                eng.stop_batch()
            st.rerun()
    else:
        with st.container(border=True):
            st.markdown("**Batch options**")
            o1, o2 = st.columns(2)
            name = o1.text_input("Batch name (optional)", key="opt_name",
                                 placeholder="Leave empty for a default name",
                                 help="If empty, the batch is saved as 'Batch <number>'.")
            track_inside = o2.checkbox("Track people inside the office", key="opt_inside",
                                       help="Shows how many people are inside right now and the peak. "
                                            "Needs the number of people already inside when you start.")
            initial = 0
            if track_inside:
                initial = o2.number_input("People already inside at start", min_value=0, value=0,
                                          step=1, key="opt_initial")
            b1, b2, _ = st.columns([1, 1, 4])
            if b1.button("Start batch", type="primary"):
                if not cfg["url"]:
                    st.error("Set the camera link in Camera Settings first.")
                else:
                    eng.start_batch(user["id"], name, initial, track_inside)
                    st.rerun()
            if s["running"]:
                if b2.button("Stop test"):
                    eng.stop()
                    st.rerun()
            elif b2.button("Test run (not saved)"):
                if not cfg["url"]:
                    st.error("Set the camera link in Camera Settings first.")
                else:
                    eng.start_preview(track_inside)
                    st.rerun()
else:
    st.caption("Viewer access: you can monitor and read history. Only administrators start or stop batches.")


@st.fragment(run_every=0.3 if s["running"] else None)
def live():
    s = eng.state()
    if s["error"]:
        b = badge("Error", "error")
    elif s["batch_id"]:
        b = badge(f"Recording: {s['batch_name']}", "live")
    elif s["running"]:
        b = badge("Test run (not saved)", "test")
    else:
        b = badge("Stopped", "idle")
    st.markdown(f'{b} &nbsp; <span class="pc-sub">{s["status"]}</span>', unsafe_allow_html=True)

    cam_col, num_col = st.columns([3, 2], gap="medium")

    # Left: the picture only, so starting a batch never pushes the numbers off screen.
    with cam_col:
        if s["jpg"]:
            show_image(s["jpg"])
        elif s["running"]:
            st.info("Connecting to the camera...")
        else:
            st.info("The camera is stopped. Start a batch or a test run.")

    # Right: counts, then what the engine can see, then the log.
    with num_col:
        items = [("In", s["n_in"]), ("Out", s["n_out"])]
        if s["track_inside"]:
            items += [("Inside now", s["inside"]), ("Peak inside", s["peak"])]
        if show_door:
            items.append(("At the door", s["at_door"]))
        items.append(("Analysed (FPS)", f"{s['fps']:.1f}"))
        if s["cam_fps"]:
            items.append(("Camera (FPS)", f"{s['cam_fps']:.1f}"))
        for i in range(0, len(items), 2):
            for col, (label, val) in zip(st.columns(2), items[i:i + 2]):
                col.metric(label, val)

        if s["error"]:
            st.error(s["error"])
        if s["jpg"] and s["running"]:
            st.caption(
                f"Camera (FPS) is what the camera sends; Analysed (FPS) is what this PC can check. "
                f"The pictures in between are skipped, so the image looks slow even while counting works. "
                f"Frames skipped so far: **{s['drops']}**. "
                f"Green box = tracked person with a number. Orange box with **?** = the AI **saw** a person "
                f"but the tracker has not accepted them yet, so they cannot be counted. "
                f"This frame: **{s['seen']} seen, {s['tracked']} tracked**. "
                f"Tracker restarted **{s['resets']}** times (should stay at 1 - if it climbs, the counting "
                f"line or detection area is being changed constantly).")
        if s["events"]:
            st.markdown("**Recent crossings**")
            st.dataframe(pd.DataFrame(s["events"], columns=["Time", "Direction", "Person"]).tail(8),
                         hide_index=True)


live()