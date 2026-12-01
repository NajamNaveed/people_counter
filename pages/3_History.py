import pandas as pd
import streamlit as st

from core.ui import fmt_dt, fmt_time, header, setup

setup("History")

from core import db
from core.auth import require_login

user = require_login()
header("Batch History", "Saved counting sessions and their crossings")

rows = db.list_batches()
if not rows:
    st.info("No batches yet. Start one from the Dashboard.")
    st.stop()

df = pd.DataFrame(rows)
df["started_at"] = pd.to_datetime(df["started_at"])
df["ended_at"] = pd.to_datetime(df["ended_at"])
for c in ("total_in", "total_out", "peak", "initial_inside"):
    df[c] = df[c].fillna(0).astype(int)
df["track_inside"] = df["track_inside"].fillna(1).astype(int)

lo, hi = df["started_at"].min().date(), df["started_at"].max().date()
rng = st.date_input("Date range", value=(lo, hi))
if len(rng) == 2:
    df = df[(df["started_at"].dt.date >= rng[0]) & (df["started_at"].dt.date <= rng[1])]
df = df.reset_index(drop=True)
if df.empty:
    st.info("No batches in this range.")
    st.stop()

m = st.columns(3)
m[0].metric("Batches", len(df))
m[1].metric("Total in", int(df["total_in"].sum()))
m[2].metric("Total out", int(df["total_out"].sum()))


def length(a, b):
    if pd.isna(b):
        return "In progress"
    sec = int((b - a).total_seconds())
    return f"{sec // 3600}h {sec % 3600 // 60}m"


tracked = df["track_inside"] == 1
view = pd.DataFrame({
    "Batch": df["display_name"],
    "Started": df["started_at"].apply(fmt_dt),
    "Ended": df["ended_at"].apply(lambda d: "In progress" if pd.isna(d) else fmt_dt(d)),
    "Duration": [length(a, b) for a, b in zip(df["started_at"], df["ended_at"])],
    "In": df["total_in"],
    "Out": df["total_out"],
    "Inside at start": [str(v) if t else "-" for v, t in zip(df["initial_inside"], tracked)],
    "Peak inside": [str(v) if t else "-" for v, t in zip(df["peak"], tracked)],
    "Started by": df["started_by_name"],
})
st.dataframe(view, hide_index=True)
st.download_button("Export batches (CSV)", view.to_csv(index=False), "batches.csv", "text/csv")

st.divider()
st.subheader("Batch details")
labels = {r.id: f"{r.display_name}  ({fmt_dt(r.started_at)})" for r in df.itertuples()}
bid = st.selectbox("Select a batch", list(labels), format_func=lambda i: labels[i])
ev = pd.DataFrame(db.get_events(bid))
if ev.empty:
    st.caption("No crossings were recorded in this batch.")
else:
    ev["ts"] = pd.to_datetime(ev["ts"])
    st.caption("Crossings per 5 minutes")
    st.bar_chart(ev.groupby([pd.Grouper(key="ts", freq="5min"), "direction"]).size().unstack(fill_value=0))
    table = pd.DataFrame({"Time": ev["ts"].apply(fmt_time), "Direction": ev["direction"], "Person": ev["track_id"]})
    st.dataframe(table, hide_index=True)
    st.download_button("Export this batch (CSV)", table.to_csv(index=False), f"batch_{bid}_events.csv", "text/csv")

finished = df.loc[df["id"] == bid, "ended_at"].notna().iloc[0]
if user["role"] == "admin" and finished and st.button("Delete this batch"):
    db.delete_batch(bid)
    st.rerun()