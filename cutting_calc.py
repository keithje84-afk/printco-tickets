import math
import streamlit as st
from db_auth import run_query

def show_cutting_calculator():
    st.header("📐 Paper Cutting & Sheet Yield Calculator")
    unit = st.radio("Measurement Units", ["mm", "in", "pt"], horizontal=True)

    sizes = run_query("SELECT * FROM paper_sizes ORDER BY id", fetch=True)
    size_options = {"Custom Dimensions": None}
    for s in sizes:
        w = s["mm_width"] if unit == "mm" else (s["inches_width"] if unit == "in" else s["pts_width"])
        h = s["mm_height"] if unit == "mm" else (s["inches_height"] if unit == "in" else s["pts_height"])
        size_options[f"{s['paper']} ({s['cat']}) — {w} × {h} {unit}"] = (float(w), float(h))

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("1. Parent Stock Sheet")
        p_choice = st.selectbox("Parent Sheet Preset", list(size_options.keys()), index=min(5, len(size_options) - 1))
        def_pw, def_ph = size_options[p_choice] if size_options[p_choice] else (450.0, 640.0)
        p_w = st.number_input(f"Parent Width ({unit})", min_value=0.1, value=def_pw, step=1.0)
        p_h = st.number_input(f"Parent Height ({unit})", min_value=0.1, value=def_ph, step=1.0)
        margin = st.number_input(f"Gripper / Sheet Margin per edge ({unit})", min_value=0.0, value=0.0, step=1.0)

    with c2:
        st.subheader("2. Finished Piece (Trim)")
        t_choice = st.selectbox("Finished Piece Preset", list(size_options.keys()), index=0)
        def_tw, def_th = size_options[t_choice] if size_options[t_choice] else (85.0, 55.0)
        t_w = st.number_input(f"Trim Width ({unit})", min_value=0.1, value=def_tw, step=1.0)
        t_h = st.number_input(f"Trim Height ({unit})", min_value=0.1, value=def_th, step=1.0)
        b_col, g_col = st.columns(2)
        bleed = b_col.number_input(f"Bleed per edge ({unit})", min_value=0.0, value=0.0, step=0.5)
        gutter = g_col.number_input(f"Gutter / Gap ({unit})", min_value=0.0, value=0.0, step=0.5)

    c3, c4, c5 = st.columns(3)
    req_qty = c3.number_input("Required Finished Pieces", min_value=1, value=1000, step=100)
    spoilage = c4.selectbox("Spoilage Allowance (%)", [0, 2, 3, 5, 10], index=1)
    allow_rot = c5.checkbox("Allow 90° Rotation & Nested Offcuts", value=True)

    uw = max(0.0, p_w - 2 * margin)
    uh = max(0.0, p_h - 2 * margin)
    ew = t_w + 2 * bleed
    eh = t_h + 2 * bleed

    def grid_fit(sw, sh, pw, ph, gap):
        if pw <= 0 or ph <= 0 or sw < pw or sh < ph:
            return 0, 0, 0
        cols = int((sw + gap) // (pw + gap))
        rows = int((sh + gap) // (ph + gap))
        return cols * rows, cols, rows

    # Evaluate Normal, Rotated, and Nested (Normal + Rotated in remaining strip)
    best = {"total": 0, "label": "", "boxes": []}

    def evaluate_layout(sw, sh, pw, ph, rw, rh, label_prefix, swapped=False):
        nonlocal best
        main_cnt, cols, rows = grid_fit(sw, sh, pw, ph, gutter)
        if main_cnt == 0:
            return
        boxes = []
        for r in range(rows):
            for c in range(cols):
                boxes.append((c * (pw + gutter), r * (ph + gutter), pw, ph, "main"))

        nested_cnt = 0
        if allow_rot:
            # Check right offcut strip
            used_w = cols * pw + (cols - 1) * gutter
            rem_w = sw - used_w - gutter
            r_cnt, r_cols, r_rows = grid_fit(rem_w, sh, rw, rh, gutter)
            # Check bottom offcut strip
            used_h = rows * ph + (rows - 1) * gutter
            rem_h = sh - used_h - gutter
            b_cnt, b_cols, b_rows = grid_fit(sw, rem_h, rw, rh, gutter)

            if r_cnt >= b_cnt and r_cnt > 0:
                nested_cnt = r_cnt
                ox = used_w + gutter
                for r in range(r_rows):
                    for c in range(r_cols):
                        boxes.append((ox + c * (rw + gutter), r * (rh + gutter), rw, rh, "nested"))
            elif b_cnt > 0:
                nested_cnt = b_cnt
                oy = used_h + gutter
                for r in range(b_rows):
                    for c in range(b_cols):
                        boxes.append((c * (rw + gutter), oy + r * (rh + gutter), rw, rh, "nested"))

        tot = main_cnt + nested_cnt
        lbl = f"{label_prefix} + {nested_cnt} Nested" if nested_cnt > 0 else label_prefix
        if tot > best["total"]:
            best = {"total": tot, "label": lbl, "boxes": boxes}

    evaluate_layout(uw, uh, ew, eh, eh, ew, "Normal")
    if allow_rot:
        evaluate_layout(uw, uh, eh, ew, ew, eh, "Rotated 90°")

    st.divider()
    if best["total"] == 0:
        st.error("Finished piece is larger than the usable parent sheet area.")
        return

    target_pieces = math.ceil(req_qty * (1 + spoilage / 100.0))
    sheets_req = math.ceil(target_pieces / best["total"])
    total_produced = sheets_req * best["total"]
    util_pct = ((best["total"] * ew * eh) / (p_w * p_h)) * 100

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Best Yield / Sheet", f"{best['total']} pcs", best["label"])
    m2.metric("Sheets Required", f"{sheets_req:,}", f"Incl. {spoilage}% spoilage")
    m3.metric("Total Pieces Cut", f"{total_produced:,}", f"+{total_produced - req_qty:,} overrun")
    m4.metric("Sheet Utilization", f"{util_pct:.1f}%", f"{100 - util_pct:.1f}% waste")

    # Visual SVG Diagram (Green = Primary orientation, Blue = Nested 90° offcut pieces)
    scale = min(500 / p_w, 360 / p_h)
    svg_w, svg_h = p_w * scale, p_h * scale
    rects = [f'<rect x="0" y="0" width="{svg_w}" height="{svg_h}" fill="#f8f9fa" stroke="#333" stroke-width="2"/>']
    if margin > 0:
        rects.append(f'<rect x="{margin*scale}" y="{margin*scale}" width="{uw*scale}" height="{uh*scale}" fill="none" stroke="#999" stroke-dasharray="4"/>')

    for bx, by, bw, bh, kind in best["boxes"]:
        rx, ry = (margin + bx) * scale, (margin + by) * scale
        rw, rh = bw * scale, bh * scale
        fill = "#2e7d32" if kind == "main" else "#1565c0"
        stroke = "#1b5e20" if kind == "main" else "#0d47a1"
        rects.append(f'<rect x="{rx}" y="{ry}" width="{rw}" height="{rh}" fill="{fill}" fill-opacity="0.28" stroke="{stroke}" stroke-width="1.2"/>')

    st.markdown(f'<svg width="{svg_w}" height="{svg_h}">{"".join(rects)}</svg>', unsafe_allow_html=True)
    st.caption("🟩 Primary Orientation | 🟦 Nested 90°-Rotated Pieces (Offcut Yield)")
