import re
from datetime import date
import psycopg2
from psycopg2.extras import RealDictCursor
import streamlit as st


def get_conn():
    return psycopg2.connect(st.secrets["DATABASE_URL"])


def run_query(sql, params=None, fetch=False):
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params or ())
            result = cur.fetchall() if fetch else None
            conn.commit()
            return result
    finally:
        conn.close()

        conn.close()


def is_password_valid(pw: str) -> bool:
    if len(pw) < 8:
        return False
    has_upper = bool(re.search(r"[A-Z]", pw))
    has_lower = bool(re.search(r"[a-z]", pw))
    has_digit = bool(re.search(r"[0-9]", pw))
    has_symbol = bool(re.search(r"[^A-Za-z0-9]", pw))
    return has_upper and has_lower and has_digit and has_symbol


def is_password_reused(user_id: int, new_pw: str) -> bool:
    rows = run_query("SELECT old_password FROM password_history WHERE user_id = %s", (user_id,), fetch=True)
    return any(r["old_password"] == new_pw for r in rows)


def update_user_password(user_id: int, new_pw: str, force_next_login: bool = False):
    if not is_password_valid(new_pw):
        return False, "Password must be at least 8 characters with 1 uppercase, 1 lowercase, 1 number, and 1 symbol."
    if is_password_reused(user_id, new_pw):
        return False, "This password has been used previously. Please choose a different one."
    last_chg = None if force_next_login else date.today()
    run_query(
        "UPDATE users SET current_password = %s, last_changed = %s WHERE user_id = %s",
        (new_pw, last_chg, user_id),
    )
    run_query("INSERT INTO password_history (user_id, old_password) VALUES (%s, %s)", (user_id, new_pw))
    return True, "Password updated successfully!"
