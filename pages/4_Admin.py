import pandas as pd
import streamlit as st

from core.ui import header, setup

setup("Users")

from core import db
from core.auth import require_login

user = require_login(admin_only=True)
header("User Management", "Create accounts and control who can start batches")

with st.container(border=True):
    st.subheader("Add user")
    with st.form("add", clear_on_submit=True):
        u = st.text_input("Username")
        p = st.text_input("Password (minimum 6 characters)", type="password")
        role = st.selectbox("Role", ["viewer", "admin"], help="Viewers can monitor and read history only.")
        if st.form_submit_button("Create user", type="primary"):
            if len(u.strip()) < 3 or len(p) < 6:
                st.error("Username needs 3+ characters and password 6+.")
            elif db.create_user(u.strip(), p, role):
                st.success(f"User '{u.strip()}' created.")
            else:
                st.error("That username already exists.")

users = db.list_users()
st.subheader("All users")
st.dataframe(pd.DataFrame(users).rename(columns={"id": "ID", "username": "Username", "role": "Role",
                                                  "created_at": "Created"}), hide_index=True)

with st.container(border=True):
    st.subheader("Manage a user")
    target = st.selectbox("User", [x["username"] for x in users])
    newpw = st.text_input("New password", type="password")
    c1, c2, _ = st.columns([1, 1, 3])
    if c1.button("Reset password"):
        if len(newpw) < 6:
            st.error("Password needs 6+ characters.")
        else:
            db.set_password(target, newpw)
            st.success("Password changed.")
    if c2.button("Delete user"):
        if target == user["username"]:
            st.error("You cannot delete your own account.")
        else:
            db.delete_user(target)
            st.rerun()