"""Look and feel shared by every page: theme, headers, badges, 12-hour time formatting."""
import html

import streamlit as st

APP_NAME = "FlowCount"                  # change this to your product / company name
TAGLINE = "Entry and exit analytics"

_CSS = """
<style>
/* The toolbar stays visible: it holds the » button that reopens a closed sidebar.
   Only its action group (Deploy / recorder) is hidden. */
#MainMenu, footer, [data-testid="stDecoration"], [data-testid="stToolbarActions"], .stAppDeployButton {visibility: hidden; display: none;}
[data-testid="stExpandSidebarButton"] {visibility: visible !important;}
.block-container {padding-top: 2.2rem; max-width: 1280px;}
h1, h2, h3, h4 {font-weight: 600; letter-spacing: -0.01em; color: #0F172A;}
[data-testid="stSidebar"] {background: #FFFFFF; border-right: 1px solid #E2E8F0;}
/* Live camera picture: keep it on screen instead of stretching to full page width. */
[data-testid="stImage"] img {max-height: 62vh; max-width: 100%; width: auto !important;
                              height: auto !important; object-fit: contain; display: block;
                              margin: 0 auto; background: #0F172A; border-radius: 10px;}
[data-testid="stMetric"] {background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 14px 18px;}
[data-testid="stMetricLabel"] p {font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.06em; color: #64748B;}
[data-testid="stMetricValue"] {font-weight: 600; color: #0F172A;}
[data-testid="stVerticalBlockBorderWrapper"] {background: #FFFFFF; border-radius: 10px;}
.stButton > button, .stDownloadButton > button {border-radius: 8px; font-weight: 600;}
.pc-title {font-size: 1.8rem; font-weight: 700; color: #0F172A; letter-spacing: -0.02em;}
.pc-sub {color: #64748B; font-size: 0.95rem; margin-bottom: 1.2rem;}
.pc-brand {font-size: 1.9rem; font-weight: 800; color: #1D4ED8; letter-spacing: -0.03em;}
.pc-side {color: #475569; font-size: 0.85rem; margin: 0.2rem 0 0.6rem 0;}
.pc-badge {display: inline-block; padding: 3px 12px; border-radius: 999px; font-size: 0.78rem; font-weight: 600;}
.pc-live {background: #DCFCE7; color: #166534;}
.pc-test {background: #FEF3C7; color: #92400E;}
.pc-idle {background: #E2E8F0; color: #334155;}
.pc-error {background: #FEE2E2; color: #991B1B;}
</style>
"""


def setup(title, layout="wide"):
    """Must be the first Streamlit call on every page."""
    st.set_page_config(page_title=f"{title} | {APP_NAME}", layout=layout)
    st.markdown(_CSS, unsafe_allow_html=True)


def header(title, subtitle=""):
    st.markdown(f'<div class="pc-title">{html.escape(title)}</div>'
                f'<div class="pc-sub">{html.escape(subtitle)}</div>', unsafe_allow_html=True)


def badge(text, kind="idle"):
    return f'<span class="pc-badge pc-{kind}">{html.escape(text)}</span>'


def fmt_time(dt):
    """2:05:09 PM"""
    return dt.strftime("%I:%M:%S %p").lstrip("0")


def fmt_dt(dt, seconds=False):
    """30 Nov 2026, 2:05 PM"""
    t = dt.strftime("%I:%M:%S %p" if seconds else "%I:%M %p").lstrip("0")
    return f"{dt.day} {dt.strftime('%b %Y')}, {t}"