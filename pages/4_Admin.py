import pandas as pd
import streamlit as st

st.set_page_config(page_title="Users", page_icon="👥", layout="centered")

from core import db
from core.auth import require_login

user = require_login(admin_only=True)
st.title("👥 Users")

st.subheader("Add user")
with st.form("add", clear_on_submit=True):
    u = st.text_input("Username")
    p = st.text_input("Password (min 6 characters)", type="password")
    role = st.selectbox("Role", ["viewer", "admin"], help="Viewers can watch and read history only.")
    if st.form_submit_button("Create user"):
        if len(u.strip()) < 3 or len(p) < 6:
            st.error("Username needs 3+ characters and password 6+.")
        elif db.create_user(u.strip(), p, role):
            st.success(f"User '{u.strip()}' created.")
        else:
            st.error("That username already exists.")

users = db.list_users()
st.subheader("All users")
st.dataframe(pd.DataFrame(users), hide_index=True)

st.subheader("Manage a user")
target = st.selectbox("User", [x["username"] for x in users])
newpw = st.text_input("New password", type="password")
c1, c2 = st.columns(2)
if c1.button("Reset password"):
    if len(newpw) < 6:
        st.error("Password needs 6+ characters.")
    else:
        db.set_password(target, newpw)
        st.success("Password changed.")
if c2.button("Delete user"):
    if target == user["username"]:
        st.error("You cannot delete yourself.")
    else:
        db.delete_user(target)
        st.rerun()
