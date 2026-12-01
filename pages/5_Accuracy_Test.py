import json
import os
import tempfile

import pandas as pd
import streamlit as st

from core.ui import header, setup

setup("Accuracy Test")

from core import db
from core.auth import require_login
from core.detector import parse_truth, run_clip, score_events

user = require_login(admin_only=True)
cfg = db.get_camera()

header("Accuracy Test", "Upload a short clip from your camera and tell me how many people REALLY went in and out. "
           "The same detection + counting runs on the clip and is scored. It uses the settings saved in "
           "Camera Settings: change a setting, re-run, and compare the results below.")

clip = st.file_uploader("Video clip (record it from the same camera)", type=["mp4", "avi", "mov", "mkv"])
c1, c2, c3 = st.columns(3)
true_in = c1.number_input("Real IN count", min_value=0, value=0, step=1)
true_out = c2.number_input("Real OUT count", min_value=0, value=0, step=1)
tol = c3.slider("Time tolerance (sec)", 0.5, 5.0, 2.0, 0.5,
                help="Only used for the optional exact-times scoring.")
truth_txt = st.text_area(
    "Optional, stricter scoring: the exact time of every real crossing, one per line (seconds, then IN or OUT)",
    placeholder="12.5 IN\n20 OUT\n31.2 IN", height=100,
    help="If you fill this in, these lines are the truth and the counts above are ignored. "
         "It catches a missed person + a false count that cancel each other out.")

if st.button("Run test", type="primary", disabled=clip is None):
    suffix = os.path.splitext(clip.name)[1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f:
        f.write(clip.getbuffer())
        path = f.name
    bar = st.progress(0.0, text="Analyzing clip...")
    try:
        r = run_clip(path, cfg, progress=lambda p: bar.progress(p, text=f"Analyzing clip... {p:.0%}"))
    finally:
        os.remove(path)
    bar.empty()
    truth = parse_truth(truth_txt)
    if truth:
        t_in, t_out = sum(d == "IN" for _, d in truth), sum(d == "OUT" for _, d in truth)
    else:
        t_in, t_out = int(true_in), int(true_out)
    d_in = sum(d == "IN" for _, d, _ in r["events"])
    d_out = len(r["events"]) - d_in
    total_true = t_in + t_out
    acc = max(0.0, 1 - abs((d_in + d_out) - total_true) / max(total_true, 1))
    sc = score_events(r["events"], truth, tol) if truth else None
    st.session_state["test"] = dict(
        clip=clip.name, r=r, t_in=t_in, t_out=t_out, d_in=d_in, d_out=d_out, acc=acc, sc=sc,
        settings={k: cfg[k] for k in ("model", "imgsz", "max_width", "conf", "band", "cooldown",
                                      "confirm", "track_point", "axis", "line_pos")},
    )

T = st.session_state.get("test")
if T:
    st.divider()
    st.subheader(f"Result for {T['clip']}")
    m = st.columns(5)
    m[0].metric("IN (detected / real)", f"{T['d_in']} / {T['t_in']}")
    m[1].metric("OUT (detected / real)", f"{T['d_out']} / {T['t_out']}")
    m[2].metric("Count accuracy", f"{T['acc']:.0%}")
    if T["sc"]:
        m[3].metric("Precision", f"{T['sc']['precision']:.0%}", help="Of the crossings it counted, how many were real.")
        m[4].metric("Recall", f"{T['sc']['recall']:.0%}", help="Of the real crossings, how many it caught.")
        st.caption(f"Correct: {T['sc']['tp']} · False counts: {T['sc']['fp']} · Missed: {T['sc']['fn']} · F1: {T['sc']['f1']:.0%}")
    st.caption(f"Clip length {T['r']['seconds']:.0f}s. Processed at {T['r']['proc_fps']:.1f} FPS on this PC. "
               "If that is lower than your camera's FPS, the live view will skip frames too.")
    ev = pd.DataFrame([(f"{int(t // 60):02d}:{t % 60:04.1f}", d, tid) for t, d, tid in T["r"]["events"]],
                      columns=["Time in clip", "Direction", "Person #"])
    if not ev.empty:
        st.dataframe(ev, hide_index=True)
    if st.button("Save this result"):
        db.add_test(T["clip"], T["settings"], T["t_in"], T["t_out"], T["d_in"], T["d_out"],
                    T["acc"], T["sc"]["f1"] if T["sc"] else None, T["r"]["proc_fps"])
        st.success("Saved. Compare it with other runs below.")

tests = db.list_tests()
if tests:
    st.divider()
    st.subheader("Saved tests")
    rows = []
    for t in tests:
        s = json.loads(t["settings"])
        rows.append({
            "Time": t["ts"], "Clip": t["clip"], "Model": s["model"], "Size": s["imgsz"],
            "Width": s["max_width"], "Conf": s["conf"], "Zone": s["band"], "Point": s["track_point"],
            "Real IN/OUT": f"{t['true_in']}/{t['true_out']}", "Found IN/OUT": f"{t['det_in']}/{t['det_out']}",
            "Accuracy": f"{t['accuracy']:.0%}", "F1": "" if t["f1"] is None else f"{t['f1']:.0%}",
            "FPS": round(t["proc_fps"], 1),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True)