import base64
import io
from datetime import date, datetime
import pandas as pd
import pypdfium2 as pdfium
import streamlit as st
from cutting_calc import show_cutting_calculator
from db_auth import is_password_valid, run_query, update_user_password
from pdf_gen import generate_combined_tickets_pdf

st.set_page_config(page_title="The Printco - Job Ticket System", page_icon="🖨️", layout="wide")

st.markdown(
    """<style>
    .block-container { padding-top: 1.5rem; padding-bottom: 1rem; }
    div[data-testid="stMetricValue"] { font-size: 1.45rem !important; }
    div[data-testid="stMetricLabel"] p { font-size: 0.85rem !important; }
    ::-webkit-scrollbar { width: 12px; height: 12px; }
    ::-webkit-scrollbar-track { background: #e9ecef; border-radius: 6px; }
    ::-webkit-scrollbar-thumb { background: #6c757d; border-radius: 6px; border: 2px solid #e9ecef; }
    ::-webkit-scrollbar-thumb:hover { background: #343a40; }
    </style>""",
    unsafe_allow_html=True,
)

for key, default in [
    ("user", None), ("force_pw_change", False), ("login_attempts", 0),
    ("page", "Main Menu"), ("form_seed", 0), ("prefill_job", None),
    ("prefill_title", ""), ("prefill_el_no", 1), ("just_saved", False),
    ("last_saved_rec", None), ("last_pdf_bytes", None),
]:
    if key not in st.session_state:
        st.session_state[key] = default

def render_pdf_images(pdf_bytes: bytes, view_only: bool = False, img_width: int = 380):
    doc = pdfium.PdfDocument(pdf_bytes)
    note = " (View Only — Use Search & Reprint to Print)" if view_only else ""
    for idx in range(len(doc)):
        page = doc[idx]
        bitmap = page.render(scale=1.5)
        pil_img = bitmap.to_pil()
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        st.image(buf.getvalue(), caption=f"Page {idx + 1} of {len(doc)}{note}", width=img_width)

def embed_printable_pdf(pdf_bytes: bytes, filename: str = "Tickets.pdf", key_prefix: str = "prt", sample_bytes: bytes | None = None):
    b64 = base64.b64encode(pdf_bytes).decode("utf-8")
    c_prt, c_dl = st.columns(2)
    with c_prt:
        st.components.v1.html(
            f"""<button onclick="printPdf()" style="width:100%; height:38px; background:#ff4b4b; color:white; border:none; border-radius:6px; font-weight:600; font-size:14px; cursor:pointer;">🖨️ Print Tickets Now</button>
            <script>
            function printPdf() {{
                const bin = atob("{b64}");
                const bytes = new Uint8Array(bin.length);
                for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                const url = URL.createObjectURL(new Blob([bytes], {{ type: "application/pdf" }}));
                let frame = document.getElementById("hidden-print-frame");
                if (!frame) {{
                    frame = document.createElement("iframe");
                    frame.id = "hidden-print-frame";
                    frame.style.display = "none";
                    document.body.appendChild(frame);
                }}
                frame.onload = () => {{
                    frame.contentWindow.focus();
                    frame.contentWindow.print();
                }};
                frame.src = url;
            }}
            </script>""",

            height=46,
        )
    with c_dl:
        st.download_button("⬇️ Download PDF", data=pdf_bytes, file_name=filename, mime="application/pdf", use_container_width=True, key=f"{key_prefix}_dl")
    render_pdf_images(sample_bytes or pdf_bytes, view_only=False, img_width=460)

@st.dialog("Ticket Preview (View Only)", width="large")
def show_view_only_dialog(chosen: dict, pdf_bytes: bytes):
    st.caption(f"Job **{int(chosen['job_no'])}** — Element **{chosen['element_no']}** ({chosen['title']})")
    render_pdf_images(pdf_bytes, view_only=True, img_width=520)
    if st.button("Close Preview", type="primary", use_container_width=True):
        st.rerun()

def reset_for_next_element(rec: dict):
    st.session_state.prefill_job = int(rec["job_no"])
    st.session_state.prefill_title = rec["title"]
    st.session_state.prefill_el_no = int(rec["element_no"]) + 1
    st.session_state.just_saved = False
    st.session_state.last_pdf_bytes = None
    st.session_state.form_seed += 1

def reset_for_new_job():
    st.session_state.prefill_job = None
    st.session_state.prefill_title = ""
    st.session_state.prefill_el_no = 1
    st.session_state.just_saved = False
    st.session_state.last_pdf_bytes = None
    st.session_state.form_seed += 1

@st.dialog("Job Saved and Tickets ready to Print", width="large")
def show_completion_dialog(job_rec: dict, pdf_bytes: bytes | None, sample_bytes: bytes | None = None):
    st.success(f"Job **{int(job_rec['job_no'])}** — Element **{job_rec['element_no']}** saved.")
    left_col, right_col = st.columns([1.3, 1])

    with left_col:
        if pdf_bytes:
            render_pdf_images(sample_bytes or pdf_bytes, view_only=False, img_width=340)

    with right_col:
        if pdf_bytes:
            b64 = base64.b64encode(pdf_bytes).decode("utf-8")
            fname = f"Job_{int(job_rec['job_no'])}_El{job_rec['element_no']}.pdf"
            st.components.v1.html(
                f"""<button onclick="printPdf()" style="width:100%; height:40px; background:#ff4b4b; color:white; border:none; border-radius:6px; font-weight:600; font-size:15px; cursor:pointer;">🖨️ Print Tickets Now</button>
            <script>
            function printPdf() {{
                const bin = atob("{b64}");
                const bytes = new Uint8Array(bin.length);
                for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                const url = URL.createObjectURL(new Blob([bytes], {{ type: "application/pdf" }}));
                let frame = document.getElementById("hidden-print-frame");
                if (!frame) {{
                    frame = document.createElement("iframe");
                    frame.id = "hidden-print-frame";
                    frame.style.display = "none";
                    document.body.appendChild(frame);
                }}
                frame.onload = () => {{
                    frame.contentWindow.focus();
                    frame.contentWindow.print();
                }};
                frame.src = url;
            }}
            </script>""",

                height=48,
            )
            st.download_button("⬇️ Download PDF", data=pdf_bytes, file_name=fname, mime="application/pdf", use_container_width=True, key="dlg_dl")

        st.markdown("<div style='height: 68px;'></div>", unsafe_allow_html=True)
        st.subheader("Next Steps")
        if st.button("➕ Add Element", type="primary", use_container_width=True, key="dlg_add_el"):
            reset_for_next_element(job_rec)
            st.rerun()
        if st.button("🆕 New Job", use_container_width=True, key="dlg_new_job"):
            reset_for_new_job()
            st.rerun()
        if st.button("🏠 Main Menu", use_container_width=True, key="dlg_main_menu"):
            reset_for_new_job()
            st.session_state.page = "Main Menu"
            st.rerun()

def show_login():
    st.title("🖨️ The Printco (Bristol) — Job Ticket System")
    if st.session_state.login_attempts >= 3:
        st.error("Maximum login attempts (3) exceeded. Refresh browser to try again.")
        return
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Log In", type="primary"):
            rows = run_query("SELECT * FROM users WHERE username = %s", (username.strip(),), fetch=True)
            if rows and rows[0]["current_password"] == password:
                u = dict(rows[0])
                st.session_state.user = u
                st.session_state.login_attempts = 0
                st.session_state.force_pw_change = not u["last_changed"] or (date.today() - u["last_changed"]).days >= 60
                st.session_state.page = "Main Menu"
                st.rerun()
            else:
                st.session_state.login_attempts += 1
                st.error(f"Invalid login. Attempts remaining: {3 - st.session_state.login_attempts}")

def show_force_password_change():
    u = st.session_state.user
    st.warning(f"Hello **{u['username']}**, please set a new password to continue.")
    with st.form("change_pw_form"):
        new_pw = st.text_input("New Password", type="password")
        conf_pw = st.text_input("Confirm New Password", type="password")
        if st.form_submit_button("Update Password", type="primary"):
            if new_pw != conf_pw:
                st.error("Passwords do not match.")
            else:
                ok, msg = update_user_password(u["user_id"], new_pw, force_next_login=False)
                if ok:
                    st.session_state.force_pw_change = False
                    st.rerun()
                else:
                    st.error(msg)

if not st.session_state.user:
    show_login()
    st.stop()
if st.session_state.force_pw_change:
    show_force_password_change()
    st.stop()

user = st.session_state.user
with st.sidebar:
    st.markdown("### 🖨️ theprintco BRISTOL")
    st.caption(f"User: **{user['username']}** ({user['role']})")
    st.caption(f"{datetime.now().strftime('%d/%m/%Y %H:%M')}")
    st.divider()
    nav_items = ["Main Menu", "Input New Job", "Search & Reprint", "View All Jobs", "Paper Sizes Reference", "Paper Cutting Calculator"]
    if user["role"] == "Admin":
        nav_items.append("Admin & Maintenance")
    choice = st.radio("Navigation", nav_items, index=nav_items.index(st.session_state.page))
    if choice != st.session_state.page:
        st.session_state.page = choice
        st.rerun()
    st.divider()
    if st.button("Log Out"):
        st.session_state.user = None
        st.rerun()
page = st.session_state.page

if page == "Main Menu":
    st.title("🖨️ The Printco (Bristol) — Main Menu")
    st.write(f"Welcome back, **{user['username']}**. Select an option below to begin:")
    st.divider()
    c1, c2 = st.columns(2)
    with c1:
        if st.button("📝 Input New Job / Element", type="primary", use_container_width=True):
            reset_for_new_job()
            st.session_state.page = "Input New Job"
            st.rerun()
        if st.button("📋 View All Jobs", use_container_width=True):
            st.session_state.page = "View All Jobs"
            st.rerun()
        if st.button("📐 Paper Cutting Calculator", use_container_width=True):
            st.session_state.page = "Paper Cutting Calculator"
            st.rerun()
    with c2:
        if st.button("🔄 Search & Reprint Tickets", use_container_width=True):
            st.session_state.page = "Search & Reprint"
            st.rerun()
        if st.button("📏 Standard Paper Sizes Reference", use_container_width=True):
            st.session_state.page = "Paper Sizes Reference"
            st.rerun()
        if user["role"] == "Admin":
            if st.button("🔐 Admin & User Maintenance", use_container_width=True):
                st.session_state.page = "Admin & Maintenance"
                st.rerun()

elif page == "Input New Job":
    st.subheader("Input Job Details")
    s = st.session_state.form_seed

    if st.session_state.just_saved and st.session_state.last_saved_rec:
        rec = st.session_state.last_saved_rec
        st.info(f"✅ Job **{int(rec['job_no'])}** (Element {rec['element_no']}) is saved. Choose an action below:")
        ac1, ac2, ac3 = st.columns(3)
        if ac1.button("➕ Add Element", type="primary", use_container_width=True):
            reset_for_next_element(rec)
            st.rerun()
        if ac2.button("🆕 New Job", use_container_width=True):
            reset_for_new_job()
            st.rerun()
        if ac3.button("🏠 Main Menu", use_container_width=True):
            reset_for_new_job()
            st.session_state.page = "Main Menu"
            st.rerun()

    col1, col2 = st.columns(2)
    with col1:
        jn_col, _ = st.columns(2)
        job_no = jn_col.number_input("Job Number", min_value=1, step=1, value=st.session_state.prefill_job, placeholder="Job No...", key=f"jn_{s}")
        default_title = st.session_state.prefill_title
        next_el = st.session_state.prefill_el_no

        if job_no and not st.session_state.just_saved:
            existing = run_query(
                """SELECT j.title, e.* FROM jobs j JOIN job_elements e ON j.job_no = e.job_no
                   WHERE j.job_no = %s ORDER BY e.element_no""",
                (job_no,), fetch=True,
            )
            if existing:
                st.caption(f"Existing Job ({existing[0]['title']}) — adding Element #{len(existing) + 1}")
                default_title = existing[0]["title"]
                next_el = len(existing) + 1

        title = st.text_input("Title", value=default_title, key=f"ti_{s}_{job_no}")
        c_el1, c_el2 = st.columns([1, 2])
        element_no = c_el1.number_input("Element No", min_value=1, value=next_el, step=1, key=f"en_{s}_{next_el}")
        element_name = c_el2.text_input("Element Name (e.g. Cover, Text)", key=f"enm_{s}")
        p_col, sz_col = st.columns(2)
        paper = p_col.text_input("Paper (e.g. 80gsm Silk)", key=f"pa_{s}")
        size = sz_col.text_input("Size (e.g. A4, SRA2)", key=f"sz_{s}")
        q_col, sc_col = st.columns(2)
        qty = q_col.number_input("Quantity (QTY)", min_value=0, step=100, value=0, key=f"qt_{s}")
        sections = sc_col.number_input("Sections", min_value=0, step=1, value=1, key=f"sc_{s}")

    with col2:
        auto_paper_amt = sections * qty
        auto_qty_issued = auto_paper_amt + (300 * sections) if qty > 0 else 0
        m1, m2 = st.columns(2)
        m1.metric("Auto Paper Amount", f"{auto_paper_amt:,}")
        m2.metric("Auto Qty Issued (+300/sec)", f"{auto_qty_issued:,}")

        man_calc = st.number_input("Manual Qty Issued Override (0 = Auto)", min_value=0, step=100, value=0, key=f"mc_{s}")
        final_qty_issued = man_calc if man_calc > 0 else auto_qty_issued

        st.markdown("<div style='height: 92px;'></div>", unsafe_allow_html=True)

        cp1, cp2 = st.columns(2)
        prd_copies = cp1.number_input("Production Sheet Copies", min_value=1, max_value=20, value=1, key=f"pc_{s}")
        pap_copies = cp2.number_input("Paper Ticket Copies", min_value=1, max_value=20, value=1, key=f"tc_{s}")

        b1, b2 = st.columns(2)
        save_print = b1.button("💾 Save & Generate PDF", type="primary", use_container_width=True, disabled=st.session_state.just_saved)
        save_only = b2.button("💾 Save Without Printing", use_container_width=True, disabled=st.session_state.just_saved)

    if (save_print or save_only) and not st.session_state.just_saved:
        if not job_no or not title.strip():
            st.error("Please enter both a Job Number and a Title.")
        else:
            run_query(
                "INSERT INTO jobs (job_no, title, created_by) VALUES (%s, %s, %s) ON CONFLICT (job_no) DO UPDATE SET title = EXCLUDED.title",
                (job_no, title.strip(), user["username"]),
            )
            el_res = run_query(
                """INSERT INTO job_elements (job_no, element_no, element_name, paper, size, qty, sections, paper_amt, qty_issued)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING element_id""",
                (job_no, element_no, element_name.strip(), paper.strip(), size.strip(), str(qty), sections, auto_paper_amt, final_qty_issued),
                fetch=True,
            )
            el_id = el_res[0]["element_id"]
            rec = {"job_no": job_no, "title": title.strip(), "element_no": element_no, "element_name": element_name.strip(), "paper": paper.strip(), "size": size.strip(), "qty": str(qty), "qty_issued": final_qty_issued}
            st.session_state.just_saved = True
            st.session_state.last_saved_rec = rec

            if save_print:
                run_query(
                    "INSERT INTO print_log (element_id, action_type, reason, prd_copies, pap_copies, actioned_by) VALUES (%s, 'Initial Print', 'Original Job', %s, %s, %s)",
                    (el_id, prd_copies, pap_copies, user["username"]),
                )
                pdf_bytes = generate_combined_tickets_pdf(rec, prd_copies, pap_copies, is_reprint=False)
                sample_pdf = generate_combined_tickets_pdf(rec, 1, 1, is_reprint=False)
                st.session_state.last_pdf_bytes = pdf_bytes
                show_completion_dialog(rec, pdf_bytes, sample_pdf)
            else:
                run_query(
                    "INSERT INTO print_log (element_id, action_type, reason, prd_copies, pap_copies, actioned_by) VALUES (%s, 'Saved (No Print)', 'Saved Only', 0, 0, %s)",
                    (el_id, user["username"]),
                )
                show_completion_dialog(rec, None)

elif page == "Search & Reprint":
    st.header("Search for Reprint")
    search_job = st.number_input("Enter Job Number to Search", min_value=1, step=1, value=None)
    if search_job:
        results = run_query(
            """SELECT j.title, j.created_by, e.* FROM jobs j JOIN job_elements e ON j.job_no = e.job_no
               WHERE j.job_no = %s ORDER BY e.element_no""",
            (search_job,), fetch=True,
        )
        if not results:
            st.warning("Nothing found. Check the Job Number and try again.")
        else:
            df = pd.DataFrame(results)
            st.dataframe(df[["element_id", "job_no", "title", "element_no", "element_name", "paper", "size", "qty", "qty_issued"]], use_container_width=True, hide_index=True)
            options = {f"Element {r['element_no']} - {r['element_name'] or r['title']} (ID: {r['element_id']})": r for r in results}
            sel_job = dict(options[st.selectbox("Select Element to Reprint", list(options.keys()))])
            c1, c2, c3 = st.columns(3)
            reason = c1.selectbox("Reason for Reprint", ["Damaged / Spoiled", "Extra Copies Needed", "Lost Ticket", "Client Amendment", "Other"])
            extra_prd = c2.number_input("Production Sheet Copies", min_value=1, max_value=20, value=1)
            extra_pap = c3.number_input("Paper Ticket Copies", min_value=1, max_value=20, value=1)
            if st.button("🔄 Log Reprint & Open Printable PDF", type="primary"):
                run_query(
                    "INSERT INTO print_log (element_id, action_type, reason, prd_copies, pap_copies, actioned_by) VALUES (%s, 'Reprint', %s, %s, %s, %s)",
                    (sel_job["element_id"], reason, extra_prd, extra_pap, user["username"]),
                )
                pdf_bytes = generate_combined_tickets_pdf(sel_job, extra_prd, extra_pap, is_reprint=True)
                sample_pdf = generate_combined_tickets_pdf(sel_job, 1, 1, is_reprint=True)
                st.success("Reprint recorded in log!")
                embed_printable_pdf(pdf_bytes, filename=f"REPRINT_Job_{int(sel_job['job_no'])}_El{sel_job['element_no']}.pdf", key_prefix="rep", sample_bytes=sample_pdf)
elif page == "View All Jobs":
    st.header("Existing Jobs")
    rows = run_query(
        """SELECT e.element_id, j.job_no, j.title, e.element_no, e.element_name, e.paper, e.size,
                  e.qty, e.sections, e.paper_amt, e.qty_issued, j.created_by, j.created_at
           FROM jobs j JOIN job_elements e ON j.job_no = e.job_no
           ORDER BY j.job_no DESC, e.element_no ASC""",
        fetch=True,
    )
    if not rows:
        st.info("No jobs recorded yet.")
    else:
        df = pd.DataFrame(rows)
        f_col, exp_col = st.columns([3, 1])
        search_txt = f_col.text_input("Filter by Job No, Title, Paper, or User", label_visibility="collapsed", placeholder="🔍 Filter by Job No, Title, Paper, or User...")
        if search_txt:
            df = df[df.apply(lambda r: search_txt.lower() in str(r.values).lower(), axis=1)]

        buf = io.BytesIO()
        df.to_excel(buf, index=False)
        exp_col.download_button("📥 Export to Excel", data=buf.getvalue(), file_name="Printco_Jobs.xlsx", type="primary", use_container_width=True)

        st.dataframe(df, use_container_width=True, hide_index=True, height=340)

        st.divider()
        st.subheader("👁️ Inspect Ticket (View Only — No Download or Print)")
        item_map = {f"Job {int(r['job_no'])} | El {r['element_no']} ({r['element_name'] or r['title']})": r for r in df.to_dict("records")}
        if item_map:
            chosen = item_map[st.selectbox("Select Job Element to Inspect", list(item_map.keys()))]
            logs = run_query("SELECT action_type, reason, prd_copies, pap_copies, actioned_by, actioned_at FROM print_log WHERE element_id = %s ORDER BY log_id", (chosen["element_id"],), fetch=True)
            if logs:
                st.write("**Print & Activity History:**")
                st.dataframe(pd.DataFrame(logs), use_container_width=True, hide_index=True)
            if st.button("👁️ View Ticket in Browser", type="primary"):
                pdf_bytes = generate_combined_tickets_pdf(chosen, prd_copies=1, pap_copies=1, is_reprint=False)
                show_view_only_dialog(chosen, pdf_bytes)

elif page == "Paper Sizes Reference":
    st.header("Standard Paper Sizes Reference")
    sizes = run_query("SELECT * FROM paper_sizes ORDER BY id", fetch=True)
    if not sizes:
        st.info("Paper sizes table is empty.")
    else:
        df = pd.DataFrame(sizes)
        for cat, group in df.groupby("cat", sort=False):
            st.subheader(cat)
            st.dataframe(group.drop(columns=["id", "cat"]), use_container_width=True, hide_index=True)

elif page == "Paper Cutting Calculator":
    show_cutting_calculator()

elif page == "Admin & Maintenance" and user["role"] == "Admin":
    st.header("Admin & Maintenance")
    t1, t2, t3, t4 = st.tabs(["Add New User", "Manage / Reset Users", "Import Access Excel", "Clear Job Database"])
    with t1:
        with st.form("add_user_form"):
            new_u = st.text_input("New Username")
            new_role = st.selectbox("Role", ["User", "Admin"])
            temp_pw = st.text_input("Temporary Password", type="password")
            if st.form_submit_button("Add User", type="primary"):
                if not new_u.strip() or not is_password_valid(temp_pw):
                    st.error("Enter a username and valid password (8+ chars, upper, lower, digit, symbol).")
                else:
                    res = run_query(
                        "INSERT INTO users (username, current_password, role, last_changed) VALUES (%s, %s, %s, NULL) RETURNING user_id",
                        (new_u.strip(), temp_pw, new_role),
                        fetch=True,
                    )
                    run_query("INSERT INTO password_history (user_id, old_password) VALUES (%s, %s)", (res[0]["user_id"], temp_pw))
                    st.success(f"User '{new_u}' added!")
    with t2:
        all_users = run_query("SELECT user_id, username, role, last_changed FROM users ORDER BY user_id", fetch=True)
        st.dataframe(pd.DataFrame(all_users), use_container_width=True, hide_index=True)
        target_map = {u["username"]: u for u in all_users if u["username"] != "Keith"}
        if target_map:
            sel_u = target_map[st.selectbox("Select User", list(target_map.keys()))]
            reset_pw = st.text_input("New Temporary Password", type="password")
            c1, c2 = st.columns(2)
            if c1.button("Reset Password"):
                ok, msg = update_user_password(sel_u["user_id"], reset_pw, force_next_login=True)
                st.success(msg) if ok else st.error(msg)
            if c2.button("🗑️ Delete User"):
                run_query("DELETE FROM users WHERE user_id = %s", (sel_u["user_id"],))
                st.rerun()
    with t3:
        st.subheader("Import Legacy Access 'Database' Table")
        up_file = st.file_uploader("Choose Access Export File", type=["xlsx", "csv"])
        if up_file and st.button("🚀 Import Records into 3-Tier Database", type="primary"):
            imp_df = pd.read_excel(up_file) if up_file.name.endswith(".xlsx") else pd.read_csv(up_file)
            imp_df = imp_df.fillna("")
            count = 0
            for _, row in imp_df.iterrows():
                if row.get("JOB NO") == "":
                    continue
                jno = float(row["JOB NO"])
                jtitle = str(row.get("TITLE") or "Untitled").strip()
                mod_by = str(row.get("Last Modified by") or user["username"]).strip()
                run_query("INSERT INTO jobs (job_no, title, created_by) VALUES (%s, %s, %s) ON CONFLICT (job_no) DO NOTHING", (jno, jtitle, mod_by))
                el_res = run_query(
                    """INSERT INTO job_elements (job_no, element_no, element_name, paper, size, qty, sections, paper_amt, qty_issued)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING element_id""",
                    (jno, int(float(row.get("ELEMENT No") or 1)), str(row.get("ELEMENT NAME") or "").strip(), str(row.get("PAPER") or "").strip(), str(row.get("SIZE") or "").strip(), str(row.get("QTY") or "0").strip(), float(row.get("SECTIONS") or 0), float(row.get("PAPER AMT") or 0), float(row.get("QTY ISSUED") or 0)),
                    fetch=True,
                )
                run_query(
                    "INSERT INTO print_log (element_id, action_type, reason, prd_copies, pap_copies, actioned_by) VALUES (%s, 'Migrated from Access', 'Legacy Import', %s, %s, %s)",
                    (el_res[0]["element_id"], int(float(row.get("PRD SHT COPIES") or 1)), int(float(row.get("PAPER TICKET COPIES") or 1)), mod_by),
                )
                count += 1
            st.success(f"Imported **{count}** elements!")
    with t4:
        st.warning("⚠️ Permanently deletes all jobs, elements, and print logs (Users are kept).")
        confirm_pw = st.text_input("Re-enter Admin password to confirm", type="password")
        if st.button("Clear All Job Records"):
            if confirm_pw == user["current_password"]:
                run_query("TRUNCATE TABLE print_log, job_elements, jobs RESTART IDENTITY CASCADE")
                st.success("All job records cleared.")
            else:
                st.error("Incorrect password.")
