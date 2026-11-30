import pandas as pd
import streamlit as st

st.set_page_config(page_title="History", page_icon="📊", layout="wide")

from core import db
from core.auth import require_login

user = require_login()
st.title("📊 Batch History")

rows = db.list_batches()
if not rows:
    st.info("No batches yet. Start one from the Dashboard.")
    st.stop()

df = pd.DataFrame(rows)
df["started_at"] = pd.to_datetime(df["started_at"])
df["ended_at"] = pd.to_datetime(df["ended_at"])
df[["total_in", "total_out", "peak"]] = df[["total_in", "total_out", "peak"]].fillna(0).astype(int)

lo, hi = df["started_at"].min().date(), df["started_at"].max().date()
rng = st.date_input("Date range", value=(lo, hi))
if len(rng) == 2:
    df = df[(df["started_at"].dt.date >= rng[0]) & (df["started_at"].dt.date <= rng[1])]
if df.empty:
    st.info("No batches in this range.")
    st.stop()

m = st.columns(3)
m[0].metric("Batches", len(df))
m[1].metric("Total IN", int(df["total_in"].sum()))
m[2].metric("Total OUT", int(df["total_out"].sum()))

dur = (df["ended_at"] - df["started_at"]).dt.round("s").astype(str)
df["Duration"] = dur.str.replace("0 days ", "", regex=False).replace("NaT", "running")
view = df.rename(columns={
    "id": "Batch", "started_at": "Started", "ended_at": "Ended", "initial_inside": "Inside at start",
    "total_in": "IN", "total_out": "OUT", "peak": "Peak inside", "started_by_name": "Started by",
})[["Batch", "Started", "Ended", "Duration", "Inside at start", "IN", "OUT", "Peak inside", "Started by"]]
st.dataframe(view, hide_index=True)
st.download_button("⬇ Export batches (CSV)", view.to_csv(index=False), "batches.csv", "text/csv")

st.divider()
st.subheader("Batch details")
bid = st.selectbox("Batch", df["id"].tolist())
ev = pd.DataFrame(db.get_events(bid))
if ev.empty:
    st.caption("No crossings were recorded in this batch.")
else:
    ev["ts"] = pd.to_datetime(ev["ts"])
    chart = ev.groupby([pd.Grouper(key="ts", freq="5min"), "direction"]).size().unstack(fill_value=0)
    st.caption("Crossings per 5 minutes")
    st.bar_chart(chart)
    st.dataframe(ev.rename(columns={"ts": "Time", "direction": "Direction", "track_id": "Person #"}),
                 hide_index=True)
    st.download_button("⬇ Export this batch's events (CSV)", ev.to_csv(index=False),
                       f"batch_{bid}_events.csv", "text/csv")

finished = df.loc[df["id"] == bid, "ended_at"].notna().iloc[0]
if user["role"] == "admin" and finished and st.button("🗑 Delete this batch"):
    db.delete_batch(bid)
    st.rerun()
