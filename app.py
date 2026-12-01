"""Sign-in page.  Run with:  streamlit run app.py"""
import streamlit as st

from core.ui import APP_NAME, TAGLINE, setup

setup("Sign in", layout="centered")

from core import db
from core.auth import init_db

init_db()

if st.session_state.get("user"):
    st.switch_page("pages/1_Dashboard.py")

st.markdown(f'<div class="pc-brand">{APP_NAME}</div><div class="pc-sub">{TAGLINE}</div>',
            unsafe_allow_html=True)

with st.container(border=True):
    if db.user_count() == 0:
        st.subheader("Create the administrator account")
        st.caption("This is shown only once, during first-time setup.")
        with st.form("setup"):
            u = st.text_input("Username")
            p = st.text_input("Password (minimum 6 characters)", type="password")
            p2 = st.text_input("Confirm password", type="password")
            if st.form_submit_button("Create account", type="primary"):
                if len(u.strip()) < 3 or len(p) < 6:
                    st.error("Username needs 3+ characters and password 6+.")
                elif p != p2:
                    st.error("Passwords do not match.")
                else:
                    db.create_user(u.strip(), p, "admin")
                    st.rerun()
    else:
        st.subheader("Sign in")
        with st.form("login"):
            u = st.text_input("Username")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary"):
                user = db.verify_user(u.strip(), p)
                if user:
                    st.session_state["user"] = user
                    st.rerun()
                else:
                    st.error("Incorrect username or password.")