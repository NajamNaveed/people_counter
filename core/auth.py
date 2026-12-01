"""Login helpers + the shared engine (one engine for the whole app)."""
import streamlit as st

from core import db
from core.ui import APP_NAME, TAGLINE


@st.cache_resource
def init_db():
    db.init()
    return True


@st.cache_resource
def get_engine():
    from core.detector import Engine
    return Engine()


def show_image(data):
    try:
        st.image(data, width="stretch")
    except Exception:                       # older Streamlit versions
        st.image(data, use_container_width=True)


def require_login(admin_only=False):
    init_db()
    user = st.session_state.get("user")
    if not user:
        st.warning("Please sign in to continue.")
        st.page_link("app.py", label="Go to sign in")
        st.stop()
    if admin_only and user["role"] != "admin":
        st.error("This page is available to administrators only.")
        st.stop()
    with st.sidebar:
        st.markdown(f'<div class="pc-brand" style="font-size:1.3rem">{APP_NAME}</div>'
                    f'<div class="pc-side">{TAGLINE}</div>', unsafe_allow_html=True)
        st.caption(f"Signed in as **{user['username']}** ({user['role']})")
        if st.button("Sign out"):
            st.session_state.pop("user", None)
            st.rerun()
    return user