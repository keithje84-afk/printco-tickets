import base64
import calendar
import io
import re
from datetime import date, datetime
import pandas as pd
import pypdfium2 as pdfium
import streamlit as st
from cutting_calc import show_cutting_calculator
from db_auth import is_password_valid, run_query, update_user_password
from pdf_gen import generate_combined_tickets_pdf, generate_wastage_report_pdf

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
    [data-testid="stAppViewContainer"] [data-stale="true"] { opacity: 1 !important; transition: none !important; }  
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


def parse_and_format_weight(raw: str) -> tuple[bool, str]:
    val = (raw or "").strip()
    if val.lower().endswith("gsm"):
        val = val[:-3].strip()
    if not re.match(r"^\d{2,3}(\.\d{1,2})?$", val):
        return False, "Paper Weight must be a 2 or 3 digit number with up to 2 decimal places (e.g. 80, 130, 115.5)."
    if float(val) <= 0:
        return False, "Paper Weight must be greater than 0."
    return True, f"{val}gsm"


@st.cache_data(ttl=60)
def get_cached_finishes() -> list[str]:
    rows = run_query("SELECT finish FROM paper_finishes ORDER BY finish", fetch=True) or []
    return [r["finish"] for r in rows]


@st.cache_data(ttl=60)
def get_cached_size_lookup() -> dict[str, str]:
    rows = run_query("SELECT paper FROM paper_sizes", fetch=True) or []
    return {r["paper"].strip().lower(): r["paper"].strip() for r in rows if r.get("paper")}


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


def build_print_button_html(pdf_bytes: bytes, label: str = "🖨️ Print Tickets Now", height: int = 38) -> str:
    doc = pdfium.PdfDocument(pdf_bytes)
    imgs_html = []
    for idx in range(len(doc)):
        pil_img = doc[idx].render(scale=2.2).to_pil()
        if pil_img.width > pil_img.height:
            pil_img = pil_img.rotate(90, expand=True)
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")
        imgs_html.append(f'<img src="data:image/png;base64,{b64_img}" style="width:100%; height:100vh; object-fit:contain; display:block; page-break-after:always;"/>')
    all_imgs = "".join(imgs_html)
    return f"""
    <button onclick="printImgs()" style="width:100%; height:{height}px; background:#ff4b4b; color:white; border:none; border-radius:6px; font-weight:600; font-size:14px; cursor:pointer;">{label}</button>
    <div id="print-src" style="display:none;">{all_imgs}</div>
    <script>
    function printImgs() {{
        let frame = document.getElementById("hidden-print-frame");
        if (!frame) {{
            frame = document.createElement("iframe");
            frame.id = "hidden-print-frame";
            frame.style.position = "fixed";
            frame.style.width = "0";
            frame.style.height = "0";
            frame.style.border = "0";
            document.body.appendChild(frame);
        }}
        const d = frame.contentWindow.document;
        d.open();
        d.write('<html><head><style>@page{{size:A4 portrait; margin:0;}}body{{margin:0;}}</style></head><body>' + document.getElementById("print-src").innerHTML + '</body></html>');
        d.close();
        setTimeout(() => {{
            frame.contentWindow.focus();
            frame.contentWindow.print();
        }}, 250);
    }}
    </script>
    """


def embed_printable_pdf(pdf_bytes: bytes, filename: str = "Tickets.pdf", key_prefix: str = "prt", sample_bytes: bytes | None = None):
    c_prt, c_dl = st.columns(2)
    with c_prt:
        st.components.v1.html(build_print_button_html(pdf_bytes, "🖨️ Print Tickets Now", height=38), height=46)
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
            fname = f"Job_{int(job_rec['job_no'])}_El{job_rec['element_no']}.pdf"
            st.components.v1.html(build_print_button_html(pdf_bytes, "🖨️ Print Tickets Now", height=40), height=48)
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

def clear_drilldown_selection():
    st.session_state["ov_tbl_seed"] = st.session_state.get("ov_tbl_seed", 0) + 1

@st.dialog("Paper Size Detailed Breakdown (Weight -> Finish)", width="large", on_dismiss=clear_drilldown_selection)
def show_paper_size_drilldown_dialog(picked_size: str, period_text: str, sub_df: pd.DataFrame, from_dt: date, to_dt: date):

@st.dialog("Paper Size Detailed Breakdown (Weight -> Finish)", width="large")
def show_paper_size_drilldown_dialog(picked_size: str, period_text: str, sub_df: pd.DataFrame, from_dt: date, to_dt: date):
    st.caption(f"Paper Size: **{picked_size}** | Period: **{period_text}**")

    detail_grp = (
        sub_df.groupby(["paper_weight", "paper_finish"], as_index=False)
        .agg(
            jobs=("paper_finish", "count"),
            qty=("clean_qty", "sum"),
            paper_amt=("paper_amt", "sum"),
            qty_issued=("qty_issued", "sum"),
            overs=("overs", "sum"),
        )
        .sort_values(["paper_weight", "paper_finish"])
    )

    display_rows = []
    row_styles = []  # "size_hdr", "weight_hdr", "detail", "subtotal"

    # Top Paper Size Header (e.g. "A4") matching Access rptPaperUsageDetail
    display_rows.append({
        "Paper Type": picked_size,
        "No. of Jobs": "",
        "Qty": "",
        "Paper Amt": "",
        "Qty Issued": "",
        "Overs": "",
        "Wastage %": "",
    })
    row_styles.append("size_hdr")

    for weight, w_group in detail_grp.groupby("paper_weight", sort=True):
        # Bold Paper Weight Group Header (e.g. "100gsm", "120gsm")
        display_rows.append({
            "Paper Type": f"   {weight}",
            "No. of Jobs": "",
            "Qty": "",
            "Paper Amt": "",
            "Qty Issued": "",
            "Overs": "",
            "Wastage %": "",
        })
        row_styles.append("weight_hdr")

        # Indented Finish rows underneath that Paper Weight
        for _, f_row in w_group.iterrows():
            f_wastage = (f_row["overs"] / f_row["paper_amt"] * 100.0) if f_row["paper_amt"] > 0 else 0.0
            display_rows.append({
                "Paper Type": f"        {f_row['paper_finish']}",
                "No. of Jobs": f"{f_row['jobs']:,.0f}",
                "Qty": f"{f_row['qty']:,.0f}",
                "Paper Amt": f"{f_row['paper_amt']:,.0f}",
                "Qty Issued": f"{f_row['qty_issued']:,.0f}",
                "Overs": f"{f_row['overs']:,.0f}",
                "Wastage %": f"{f_wastage:.2f}%",
            })
            row_styles.append("detail")

    # Subtotal row for this Paper Size (matching "Subtotal A4" in Access)
    sub_jobs = detail_grp["jobs"].sum()
    sub_qty = detail_grp["qty"].sum()
    sub_paper = detail_grp["paper_amt"].sum()
    sub_issued = detail_grp["qty_issued"].sum()
    sub_overs = detail_grp["overs"].sum()
    sub_wastage = (sub_overs / sub_paper * 100.0) if sub_paper > 0 else 0.0

    display_rows.append({
        "Paper Type": f"Subtotal {picked_size}",
        "No. of Jobs": f"{sub_jobs:,.0f}",
        "Qty": f"{sub_qty:,.0f}",
        "Paper Amt": f"{sub_paper:,.0f}",
        "Qty Issued": f"{sub_issued:,.0f}",
        "Overs": f"{sub_overs:,.0f}",
        "Wastage %": f"{sub_wastage:.2f}%",
    })
    row_styles.append("subtotal")

    hier_df = pd.DataFrame(display_rows)

    def style_detail_rows(row):
        kind = row_styles[row.name]
        if kind == "size_hdr":
            return ["background-color: #dce6f1; font-weight: bold; color: #111827;"] * len(row)
        if kind == "weight_hdr":
            return ["background-color: #f1f5f9; font-weight: bold; color: #1f2937;"] * len(row)
        if kind == "subtotal":
            return ["background-color: #e5e7eb; font-weight: bold; border-top: 2px solid #9ca3af; color: #111827;"] * len(row)
        return [""] * len(row)

    st.dataframe(
        hier_df.style.apply(style_detail_rows, axis=1),
        use_container_width=True,
        hide_index=True,
        height=460,
    )

    pdf_rows = [list(r.values()) for r in display_rows]
    bold_flags = [k != "detail" for k in row_styles]
    det_pdf = generate_wastage_report_pdf(
        f"Paper Usage Detail - {picked_size}",
        period_text,
        list(hier_df.columns),
        pdf_rows,
        bold_flags,
    )

    b1, b2, b3 = st.columns(3)
    with b1:
        st.components.v1.html(build_print_button_html(det_pdf, "🖨️ Print Detail", height=38), height=46)
    with b2:
        det_buf = io.BytesIO()
        hier_df.to_excel(det_buf, index=False)
        st.download_button(
            "📥 Export Excel",
            data=det_buf.getvalue(),
            file_name=f"Paper_Usage_{picked_size}_{from_dt}_{to_dt}.xlsx",
            use_container_width=True,
        )
        with b3:
        if st.button("Close", type="primary", use_container_width=True):
            clear_drilldown_selection()
            st.rerun()

def show_wastage_reports():
    st.header("📊 Paper Usage & Wastage Reports")

    period_type = st.radio(
        "Select Report Period Type",
        ["Quick Preset (MTD, QTD, YTD)", "Specific Month", "Specific Quarter", "Specific Year", "Custom Date Range"],
        horizontal=True,
    )

    today = date.today()
    split_by_month = False
    c_sel, c_from, c_to = st.columns([2, 1, 1])

    if period_type == "Quick Preset (MTD, QTD, YTD)":
        preset = c_sel.selectbox("Select Preset", ["Month to Date (MTD)", "Quarter to Date (QTD)", "Year to Date (YTD)"])
        to_dt = today
        if preset.startswith("Month"):
            from_dt = date(today.year, today.month, 1)
        elif preset.startswith("Quarter"):
            q_start_month = ((today.month - 1) // 3) * 3 + 1
            from_dt = date(today.year, q_start_month, 1)
        else:
            from_dt = date(today.year, 1, 1)
        split_by_month = st.checkbox("Split summary by Month", value=False)
        c_from.date_input("From Date", value=from_dt, disabled=True)
        c_to.date_input("To Date", value=to_dt, disabled=True)

    elif period_type == "Specific Month":
        months = []
        y, m = today.year, today.month
        for _ in range(24):
            d = date(y, m, 1)
            months.append((d.strftime("%B %Y"), d))
            m -= 1
            if m == 0:
                m = 12
                y -= 1
        lbl = c_sel.selectbox("Select Month", [x[0] for x in months])
        from_dt = dict(months)[lbl]
        last_day = calendar.monthrange(from_dt.year, from_dt.month)[1]
        to_dt = date(from_dt.year, from_dt.month, last_day)
        c_from.date_input("From Date", value=from_dt, disabled=True)
        c_to.date_input("To Date", value=to_dt, disabled=True)

    elif period_type == "Specific Quarter":
        quarters = []
        q_yr = today.year
        q_num = (today.month - 1) // 3 + 1
        for _ in range(8):
            start_m = (q_num - 1) * 3 + 1
            d = date(q_yr, start_m, 1)
            quarters.append((f"Q{q_num} {q_yr}", d))
            q_num -= 1
            if q_num == 0:
                q_num = 4
                q_yr -= 1
        lbl = c_sel.selectbox("Select Quarter", [x[0] for x in quarters])
        from_dt = dict(quarters)[lbl]
        end_m = from_dt.month + 2
        last_day = calendar.monthrange(from_dt.year, end_m)[1]
        to_dt = date(from_dt.year, end_m, last_day)
        c_from.date_input("From Date", value=from_dt, disabled=True)
        c_to.date_input("To Date", value=to_dt, disabled=True)

    elif period_type == "Specific Year":
        years = [today.year - i for i in range(5)]
        sel_yr = c_sel.selectbox("Select Year", years)
        from_dt = date(sel_yr, 1, 1)
        to_dt = date(sel_yr, 12, 31)
        c_from.date_input("From Date", value=from_dt, disabled=True)
        c_to.date_input("To Date", value=to_dt, disabled=True)
        split_by_month = st.checkbox("Split summary by Month", value=True)

    else:
        c_sel.info("Enter your custom From and To dates:")
        from_dt = c_from.date_input("From Date", value=date(today.year, today.month, 1))
        to_dt = c_to.date_input("To Date", value=today)
        if from_dt > to_dt:
            st.error("From Date cannot be after To Date.")
            return
        split_by_month = st.checkbox("Split summary by Month", value=False)

    rows = run_query(
        "SELECT j.created_at, "
        "COALESCE(NULLIF(TRIM(e.paper), ''), 'Unspecified') AS paper_weight, "
        "COALESCE(NULLIF(TRIM(e.finish), ''), 'Unspecified') AS paper_finish, "
        "COALESCE(NULLIF(TRIM(e.size), ''), 'Unspecified') AS paper_size, "
        "e.qty, COALESCE(e.paper_amt, 0) AS paper_amt, COALESCE(e.qty_issued, 0) AS qty_issued "
        "FROM jobs j JOIN job_elements e ON j.job_no = e.job_no "
        "WHERE DATE(j.created_at) >= %s AND DATE(j.created_at) <= %s",
        (from_dt, to_dt),
        fetch=True,
    )

    if not rows:
        st.info(f"No job records found between **{from_dt.strftime('%d %b %Y')}** and **{to_dt.strftime('%d %b %Y')}**.")
        return

    df = pd.DataFrame(rows)
    df["clean_qty"] = pd.to_numeric(df["qty"], errors="coerce").fillna(0)
    df["paper_amt"] = pd.to_numeric(df["paper_amt"], errors="coerce").fillna(0)
    df["qty_issued"] = pd.to_numeric(df["qty_issued"], errors="coerce").fillna(0)
    df["overs"] = df["qty_issued"] - df["paper_amt"]
    df["report_month"] = pd.to_datetime(df["created_at"]).dt.to_period("M").dt.to_timestamp()

    tot_jobs = len(df)
    tot_qty = df["clean_qty"].sum()
    tot_paper = df["paper_amt"].sum()
    tot_issued = df["qty_issued"].sum()
    tot_overs = df["overs"].sum()
    tot_wastage = (tot_overs / tot_paper * 100.0) if tot_paper > 0 else 0.0

    period_text = f"{from_dt.strftime('%d %b %Y')} to {to_dt.strftime('%d %b %Y')}"
    st.divider()
    st.caption(f"Showing **{period_text}**")
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("Total Jobs", f"{tot_jobs:,}")
    k2.metric("Total Qty", f"{tot_qty:,.0f}")
    k3.metric("Paper Amt", f"{tot_paper:,.0f}")
    k4.metric("Qty Issued", f"{tot_issued:,.0f}")
    k5.metric("Total Overs", f"{tot_overs:,.0f}")
    k6.metric("Overall Wastage", f"{tot_wastage:.2f}%")

    st.subheader("1. Paper Size Summary (Click Any Row to Open Detailed Breakdown)")
    grp_cols = ["report_month", "paper_size"] if split_by_month else ["paper_size"]
    summary = (
        df.groupby(grp_cols, as_index=False)
        .agg(
            jobs=("paper_size", "count"),
            qty=("clean_qty", "sum"),
            paper_amt=("paper_amt", "sum"),
            qty_issued=("qty_issued", "sum"),
            overs=("overs", "sum"),
        )
    )
    summary["wastage_pct"] = summary.apply(
        lambda r: (r["overs"] / r["paper_amt"] * 100.0) if r["paper_amt"] > 0 else 0.0, axis=1
    )

    if split_by_month:
        summary["Month"] = summary["report_month"].dt.strftime("%B %Y")
        disp_summary = summary[["Month", "paper_size", "jobs", "qty", "paper_amt", "qty_issued", "overs", "wastage_pct"]].copy()
    else:
        disp_summary = summary[["paper_size", "jobs", "qty", "paper_amt", "qty_issued", "overs", "wastage_pct"]].copy()

    disp_summary.columns = (["Month"] if split_by_month else []) + [
        "Paper Size", "No. of Jobs", "Qty", "Paper Amt", "Qty Issued", "Overs", "Wastage %"
    ]

    event = st.dataframe(
        disp_summary.style.format({
            "No. of Jobs": "{:,.0f}",
            "Qty": "{:,.0f}",
            "Paper Amt": "{:,.0f}",
            "Qty Issued": "{:,.0f}",
            "Overs": "{:,.0f}",
            "Wastage %": "{:.2f}%",
        }),
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key=f"paper_usage_overview_tbl_{st.session_state.get('ov_tbl_seed', 0)}",
    )

    ov_pdf_rows = [
        ([r["Month"]] if split_by_month else []) + [
            str(r["Paper Size"]),
            f"{r['No. of Jobs']:,.0f}",
            f"{r['Qty']:,.0f}",
            f"{r['Paper Amt']:,.0f}",
            f"{r['Qty Issued']:,.0f}",
            f"{r['Overs']:,.0f}",
            f"{r['Wastage %']:.2f}%",
        ]
        for _, r in disp_summary.iterrows()
    ]
    ov_pdf = generate_wastage_report_pdf("Paper Usage Summary", period_text, list(disp_summary.columns), ov_pdf_rows)

    b_ov1, b_ov2 = st.columns(2)
    with b_ov1:
        st.components.v1.html(build_print_button_html(ov_pdf, "🖨️ Print Summary Report", height=38), height=46)
    with b_ov2:
        ov_buf = io.BytesIO()
        disp_summary.to_excel(ov_buf, index=False)
        st.download_button(
            "📥 Export Summary Excel",
            data=ov_buf.getvalue(),
            file_name=f"Paper_Usage_Overview_{from_dt}_{to_dt}.xlsx",
            use_container_width=True,
        )

    sel_rows = event.selection.rows if event and hasattr(event, "selection") else []
    if sel_rows:
        clicked_size = disp_summary.iloc[sel_rows[0]]["Paper Size"]
        show_paper_size_drilldown_dialog(
            clicked_size,
            period_text,
            df[df["paper_size"] == clicked_size].copy(),
            from_dt,
            to_dt,
        )

@st.fragment
def show_input_new_job():
    st.subheader("Input Job Details")
    s = st.session_state.form_seed

    if st.session_state.just_saved and st.session_state.last_saved_rec:
        rec = st.session_state.last_saved_rec
        st.info(f"✅ Job **{int(rec['job_no'])}** (Element {rec['element_no']}) is saved. Choose an action below:")
        ac1, ac2, ac3 = st.columns(3)
        if ac1.button("➕ Add Element", type="primary", use_container_width=True):
            reset_for_next_element(rec)
            st.rerun(scope="app")
        if ac2.button("🆕 New Job", use_container_width=True):
            reset_for_new_job()
            st.rerun(scope="app")
        if ac3.button("🏠 Main Menu", use_container_width=True):
            reset_for_new_job()
            st.session_state.page = "Main Menu"
            st.rerun(scope="app")

    finish_list = get_cached_finishes()
    size_lookup = get_cached_size_lookup()

    def normalize_size_input():
        k = f"sz_{s}"
        raw = (st.session_state.get(k) or "").strip()
        if raw:
            st.session_state[k] = size_lookup.get(raw.lower(), raw.upper())

    col1, col2 = st.columns(2)
    with col1:
        jn_col, _ = st.columns(2)
        job_no = jn_col.number_input("Job Number", min_value=1, step=1, value=st.session_state.prefill_job, placeholder="Job No...", key=f"jn_{s}")
        default_title = st.session_state.prefill_title
        next_el = st.session_state.prefill_el_no

        if job_no and not st.session_state.just_saved:
            existing = run_query(
                "SELECT j.title, e.* FROM jobs j JOIN job_elements e ON j.job_no = e.job_no "
                "WHERE j.job_no = %s ORDER BY e.element_no",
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

        pw_col, fn_col = st.columns(2)
        paper_raw = pw_col.text_input("Paper Weight (Number Only, e.g. 130)", placeholder="e.g. 80, 130, 115.5", key=f"pa_{s}")
        if paper_raw.strip():
            ok_w, w_msg = parse_and_format_weight(paper_raw)
            if ok_w:
                pw_col.caption(f"Saves as: **{w_msg}**")
            else:
                pw_col.warning(w_msg)

        finish_options = ["Please Select..."] + finish_list + ["➕ Add New Finish..."]
        sel_finish = fn_col.selectbox("Select Paper Finish", finish_options, key=f"fn_{s}")
        final_finish = ""
        if sel_finish == "➕ Add New Finish...":
            new_fin = fn_col.text_input("Enter New Finish Name", key=f"new_fn_{s}").strip()
            if new_fin:
                if fn_col.button("Save Finish to List", key=f"save_fn_{s}"):
                    run_query("INSERT INTO paper_finishes (finish) VALUES (%s) ON CONFLICT (finish) DO NOTHING", (new_fin,))
                    get_cached_finishes.clear()
                    st.success(f"Added '{new_fin}' to finishes list!")
                    st.rerun()
                final_finish = new_fin
        elif sel_finish != "Please Select...":
            final_finish = sel_finish

        sz_col, _ = st.columns(2)
        size_raw = sz_col.text_input("Size (e.g. A4, SRA2)", key=f"sz_{s}", on_change=normalize_size_input)
        size_clean = size_raw.strip()
        confirm_custom_size = True
        if size_clean:
            matched_size = size_lookup.get(size_clean.lower())
            if matched_size:
                size_clean = matched_size
            else:
                sz_col.warning(f"'{size_clean}' is not in Standard Paper Sizes.")
                confirm_custom_size = sz_col.checkbox(
                    f"Confirm '{size_clean}' is a Custom Size",
                    value=False,
                    key=f"cust_sz_{s}_{size_clean}",
                )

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
        ok_weight, formatted_paper = parse_and_format_weight(paper_raw)
        if not job_no or not title.strip():
            st.error("Please enter both a Job Number and a Title.")
        elif not ok_weight:
            st.error(formatted_paper)
        elif not final_finish:
            st.error("Please select or enter a Paper Finish.")
        elif not size_clean:
            st.error("Please enter a Paper Size.")
        elif not confirm_custom_size:
            st.error(f"Please tick the confirmation box to proceed with custom size '{size_clean}'.")
        else:
            if sel_finish == "➕ Add New Finish..." and final_finish:
                run_query("INSERT INTO paper_finishes (finish) VALUES (%s) ON CONFLICT (finish) DO NOTHING", (final_finish,))
                get_cached_finishes.clear()

            run_query(
                "INSERT INTO jobs (job_no, title, created_by) VALUES (%s, %s, %s) ON CONFLICT (job_no) DO UPDATE SET title = EXCLUDED.title",
                (job_no, title.strip(), user["username"]),
            )
            el_res = run_query(
                "INSERT INTO job_elements (job_no, element_no, element_name, paper, finish, size, qty, sections, paper_amt, qty_issued) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING element_id",
                (job_no, element_no, element_name.strip(), formatted_paper, final_finish, size_clean, str(qty), sections, auto_paper_amt, final_qty_issued),
                fetch=True,
            )
            el_id = el_res[0]["element_id"]
            rec = {
                "job_no": job_no, "title": title.strip(), "element_no": element_no,
                "element_name": element_name.strip(), "paper": formatted_paper, "finish": final_finish,
                "size": size_clean, "qty": str(qty), "qty_issued": final_qty_issued,
            }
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
    nav_items = [
        "Main Menu",
        "Input New Job",
        "Search & Reprint",
        "View All Jobs",
        "Reports",
        "Paper Sizes Reference",
        "Paper Cutting Calculator",
    ]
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
        if st.button("📊 Paper Usage & Wastage Reports", use_container_width=True):
            st.session_state.page = "Reports"
            st.rerun()
        if st.button("📏 Standard Paper Sizes Reference", use_container_width=True):
            st.session_state.page = "Paper Sizes Reference"
            st.rerun()
        if user["role"] == "Admin":
            if st.button("🔐 Admin & User Maintenance", use_container_width=True):
                st.session_state.page = "Admin & Maintenance"
                st.rerun()

elif page == "Input New Job":
    show_input_new_job()

elif page == "Search & Reprint":
    st.header("Search for Reprint")
    search_job = st.number_input("Enter Job Number to Search", min_value=1, step=1, value=None)
    if search_job:
        results = run_query(
            "SELECT j.title, j.created_by, e.* FROM jobs j JOIN job_elements e ON j.job_no = e.job_no "
            "WHERE j.job_no = %s ORDER BY e.element_no",
            (search_job,), fetch=True,
        )
        if not results:
            st.warning("Nothing found. Check the Job Number and try again.")
        else:
            df = pd.DataFrame(results)
            if "finish" not in df.columns:
                df["finish"] = ""
            st.dataframe(
                df[["element_id", "job_no", "title", "element_no", "element_name", "paper", "finish", "size", "qty", "qty_issued"]],
                use_container_width=True,
                hide_index=True,
            )
            options = {f"Element {r['element_no']} - {r['element_name'] or r['title']} (ID: {r['element_id']})": r for r in results}
            sel_job = dict(options[st.selectbox("Select Element to Reprint", list(options.keys()))])

            reason_rows = run_query("SELECT reason_text FROM reprint_reasons ORDER BY reason_text", fetch=True) or []
            reason_list = [r["reason_text"] for r in reason_rows]

            c1, c2, c3 = st.columns(3)
            sel_reason = c1.selectbox("Reason for Reprint", ["Please Select..."] + reason_list + ["➕ Add New Reason..."])
            final_reason = ""
            if sel_reason == "➕ Add New Reason...":
                new_rsn = c1.text_input("Enter New Reprint Reason").strip()
                if new_rsn:
                    if c1.button("Save Reason to List"):
                        run_query(
                            "INSERT INTO reprint_reasons (reason_text) VALUES (%s) ON CONFLICT (reason_text) DO NOTHING",
                            (new_rsn,),
                        )
                        st.success(f"Added '{new_rsn}' to reprint reasons!")
                        st.rerun()
                    final_reason = new_rsn
            elif sel_reason != "Please Select...":
                final_reason = sel_reason

            extra_prd = c2.number_input("Production Sheet Copies", min_value=1, max_value=20, value=1)
            extra_pap = c3.number_input("Paper Ticket Copies", min_value=1, max_value=20, value=1)
            if st.button("🔄 Log Reprint & Open Printable PDF", type="primary"):
                if not final_reason:
                    st.error("Please select or enter a Reason for Reprint.")
                else:
                    if sel_reason == "➕ Add New Reason...":
                        run_query(
                            "INSERT INTO reprint_reasons (reason_text) VALUES (%s) ON CONFLICT (reason_text) DO NOTHING",
                            (final_reason,),
                        )
                    run_query(
                        "INSERT INTO print_log (element_id, action_type, reason, prd_copies, pap_copies, actioned_by) VALUES (%s, 'Reprint', %s, %s, %s, %s)",
                        (sel_job["element_id"], final_reason, extra_prd, extra_pap, user["username"]),
                    )
                    pdf_bytes = generate_combined_tickets_pdf(sel_job, extra_prd, extra_pap, is_reprint=True)
                    sample_pdf = generate_combined_tickets_pdf(sel_job, 1, 1, is_reprint=True)
                    st.success("Reprint recorded in log!")
                    embed_printable_pdf(pdf_bytes, filename=f"REPRINT_Job_{int(sel_job['job_no'])}_El{sel_job['element_no']}.pdf", key_prefix="rep", sample_bytes=sample_pdf)

elif page == "View All Jobs":
    st.header("Existing Jobs")
    rows = run_query(
        "SELECT e.element_id, j.job_no, j.title, e.element_no, e.element_name, e.paper, e.finish, e.size, "
        "e.qty, e.sections, e.paper_amt, e.qty_issued, j.created_by, j.created_at "
        "FROM jobs j JOIN job_elements e ON j.job_no = e.job_no "
        "ORDER BY j.job_no DESC, e.element_no ASC",
        fetch=True,
    )
    if not rows:
        st.info("No jobs recorded yet.")
    else:
        df = pd.DataFrame(rows)
        f_col, exp_col = st.columns([3, 1])
        search_txt = f_col.text_input("Filter by Job No, Title, Paper, Finish, or User", label_visibility="collapsed", placeholder="🔍 Filter by Job No, Title, Paper, Finish, or User...")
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

elif page == "Reports":
    show_wastage_reports()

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
                fin_val = str(row.get("Finish") or row.get("FINISH") or "").strip()
                run_query("INSERT INTO jobs (job_no, title, created_by) VALUES (%s, %s, %s) ON CONFLICT (job_no) DO NOTHING", (jno, jtitle, mod_by))
                el_res = run_query(
                    "INSERT INTO job_elements (job_no, element_no, element_name, paper, finish, size, qty, sections, paper_amt, qty_issued) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING element_id",
                    (
                        jno,
                        int(float(row.get("ELEMENT No") or 1)),
                        str(row.get("ELEMENT NAME") or "").strip(),
                        str(row.get("PAPER") or "").strip(),
                        fin_val,
                        str(row.get("SIZE") or "").strip(),
                        str(row.get("QTY") or "0").strip(),
                        float(row.get("SECTIONS") or 0),
                        float(row.get("PAPER AMT") or 0),
                        float(row.get("QTY ISSUED") or 0),
                    ),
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
