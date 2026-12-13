import os
from fpdf import FPDF


def place_logo(pdf: FPDF, center_x: float, y: float, width: float = 78):
    if os.path.exists("logo.png"):
        pdf.image("logo.png", x=center_x - (width / 2), y=y, w=width)
    else:
        pdf.set_font("Helvetica", "B", 26)
        pdf.set_text_color(35, 35, 35)
        pdf.set_xy(center_x - 45, y + 6)
        pdf.cell(90, 10, "theprintco BRISTOL", align="C")


def fmt_job_no(val) -> str:
    f = float(val)
    return str(int(f)) if f.is_integer() else str(val)


def generate_combined_tickets_pdf(job: dict, prd_copies: int, pap_copies: int, is_reprint: bool = False) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=False)
    job_str = fmt_job_no(job["job_no"])

    # 1. PRODUCTION SHEET(S) - A4 Portrait
    for _ in range(max(1, int(prd_copies))):
        pdf.add_page(orientation="P", format="A4")
        place_logo(pdf, center_x=105, y=102, width=82)

        pdf.set_font("Helvetica", "B", 16)
        pdf.set_text_color(0, 0, 0)
        pdf.set_xy(0, 128)
        subtitle = "Production Sheet (REPRINT)" if is_reprint else "Production Sheet"
        pdf.cell(210, 10, subtitle, align="C")

        pdf.set_font("Helvetica", "B", 12)
        pdf.set_xy(20, 148)
        pdf.cell(42, 10, "TITLE")
        pdf.set_font("Helvetica", "", 13)
        el_info = f"  [El {job['element_no']}: {job['element_name']}]" if job.get("element_name") else ""
        pdf.cell(130, 10, f"{job['title']}{el_info}")

        for label, y_pos in [("SECTIONS", 170), ("TOTAL QTY", 190), ("PALLET No", 210)]:
            pdf.set_font("Helvetica", "B", 12)
            pdf.set_xy(20, y_pos)
            pdf.cell(42, 10, label)
            pdf.set_font("Helvetica", "", 12)
            pdf.cell(125, 10, "-" * 54)

        pdf.set_font("Helvetica", "B", 13)
        pdf.set_xy(20, 240)
        pdf.cell(42, 18, "JOB No")
        pdf.set_font("Helvetica", "B", 60)
        pdf.set_xy(62, 236)
        pdf.cell(130, 22, job_str)

        pdf.set_font("Helvetica", "B", 12)
        pdf.set_xy(20, 272)
        pdf.cell(42, 10, "FINISHED QTY")
        pdf.set_font("Helvetica", "", 12)
        pdf.cell(125, 10, "-" * 54)

    # 2. PAPER TICKET(S) - A4 Landscape
    for _ in range(max(1, int(pap_copies))):
        pdf.add_page(orientation="L", format="A4")

        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(0, 0, 0)
        with pdf.rotation(angle=90, x=282, y=38):
            pdf.set_xy(282, 38)
            pdf.cell(30, 6, job_str)

        place_logo(pdf, center_x=148.5, y=82, width=82)

        pdf.set_font("Helvetica", "B", 16)
        pdf.set_xy(0, 108)
        subtitle = "Paper Ticket (REPRINT)" if is_reprint else "Paper Ticket"
        pdf.cell(297, 10, subtitle, align="C")

        pdf.set_font("Helvetica", "B", 12)
        pdf.set_xy(45, 126)
        pdf.cell(28, 10, "TITLE")
        pdf.set_font("Helvetica", "", 13)
        el_info = f"  ({job['element_name']})" if job.get("element_name") else ""
        pdf.cell(190, 10, f"{job['title']}{el_info}")

        qty_iss = fmt_job_no(job.get("qty_issued", 0))
        cols = [
            ("PAPER", str(job.get("paper") or ""), 22, 46),
            ("SIZE", str(job.get("size") or ""), 71, 42),
            ("FINISH", str(job.get("finish") or ""), 116, 62),
            ("QTY", str(job.get("qty") or ""), 181, 45),
            ("QTY ISSUED", qty_iss, 229, 48),
        ]
        for header, val, x_pos, width in cols:
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_xy(x_pos, 145)
            pdf.cell(width, 7, header)
            pdf.set_font("Helvetica", "", 12)
            pdf.set_xy(x_pos, 153)
            pdf.cell(width, 8, val)

        pdf.set_font("Helvetica", "B", 13)
        pdf.set_xy(65, 178)
        pdf.cell(32, 18, "JOB No")
        pdf.set_font("Helvetica", "B", 60)
        pdf.set_xy(98, 174)
        pdf.cell(160, 22, job_str)

    return bytes(pdf.output())


def generate_wastage_report_pdf(title: str, period_text: str, headers: list[str], rows: list[list[str]], bold_flags: list[bool] | None = None) -> bytes:
    pdf = FPDF(orientation="L", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    title = title.encode("latin-1", "replace").decode("latin-1")

    pdf.set_fill_color(35, 110, 45)
    pdf.rect(10, 10, 277, 16, style="F")
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_text_color(255, 240, 0)
    pdf.set_xy(14, 12)
    pdf.cell(200, 7, title)

    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(14, 19)
    pdf.cell(200, 5, f"Period: {period_text}")

    col_w = [72] + [int(205 / max(1, len(headers) - 1))] * (len(headers) - 1)

    pdf.set_xy(10, 30)
    pdf.set_fill_color(230, 235, 240)
    pdf.set_text_color(40, 40, 40)
    pdf.set_font("Helvetica", "B", 10)
    for idx, h in enumerate(headers):
        align = "L" if idx == 0 else "R"
        pdf.cell(col_w[idx], 8, str(h), border="B", align=align, fill=True)
    pdf.ln()

    for r_idx, row in enumerate(rows):
        is_bold = bold_flags[r_idx] if bold_flags and r_idx < len(bold_flags) else False
        if is_bold:
            pdf.set_fill_color(238, 242, 246)
            pdf.set_font("Helvetica", "B", 10)
        else:
            pdf.set_fill_color(255, 255, 255)
            pdf.set_font("Helvetica", "", 10)
        pdf.set_x(10)
        for c_idx, val in enumerate(row):
            align = "L" if c_idx == 0 else "R"
            pdf.cell(col_w[c_idx], 7, str(val), border="B", align=align, fill=is_bold)
        pdf.ln()

    return bytes(pdf.output())
