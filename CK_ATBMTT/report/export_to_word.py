"""
export_to_word.py – Xuất DT098_Report.md sang DT098_Report.docx
Chạy: python report/export_to_word.py
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt, Inches, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

ROOT = Path(__file__).parent.parent
REPORT_MD = ROOT / "report" / "DT098_Report.md"
OUTPUT_DOCX = ROOT / "report" / "DT098_Report.docx"
PLOTS_DIR = ROOT / "results" / "summary" / "plots"
EDA_DIR = PLOTS_DIR / "eda"


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def set_font(run, name="Times New Roman", size=12, bold=False, italic=False, color=None):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    if color:
        run.font.color.rgb = RGBColor(*color)


def add_heading(doc: Document, text: str, level: int):
    h = doc.add_heading(text, level=level)
    h.alignment = WD_ALIGN_PARAGRAPH.LEFT
    for run in h.runs:
        run.font.name = "Times New Roman"
        if level == 1:
            run.font.size = Pt(16)
            run.font.color.rgb = RGBColor(0x1F, 0x49, 0x7D)
        elif level == 2:
            run.font.size = Pt(14)
            run.font.color.rgb = RGBColor(0x2E, 0x74, 0xB5)
        else:
            run.font.size = Pt(12)
            run.font.color.rgb = RGBColor(0x40, 0x40, 0x40)
    return h


def add_paragraph(doc: Document, text: str, bold=False, italic=False, size=12):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    set_font(run, size=size, bold=bold, italic=italic)
    return p


def add_code_block(doc: Document, text: str):
    """Thêm khối code với font Courier New, nền xám nhạt."""
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(1)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    run.font.name = "Courier New"
    run.font.size = Pt(9)
    # Shade background
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "F2F2F2")
    pPr.append(shd)
    return p


def add_table_from_md(doc: Document, lines: list[str]):
    """Parse Markdown table lines → docx table."""
    rows = []
    for line in lines:
        if re.match(r"^\|[-| :]+\|$", line.strip()):
            continue  # separator row
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells:
            rows.append(cells)
    if not rows:
        return

    n_cols = len(rows[0])
    table = doc.add_table(rows=len(rows), cols=n_cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    for i, row_data in enumerate(rows):
        row = table.rows[i]
        for j, cell_text in enumerate(row_data):
            if j >= len(row.cells):
                break
            cell = row.cells[j]
            cell.text = cell_text
            for para in cell.paragraphs:
                for run in para.runs:
                    run.font.name = "Times New Roman"
                    run.font.size = Pt(10)
                    if i == 0:  # header row
                        run.font.bold = True
    doc.add_paragraph()


def add_image(doc: Document, img_path: Path, caption: str, width=Inches(5.5)):
    if not img_path.exists():
        add_paragraph(doc, f"[Hình: {img_path.name} – không tìm thấy file]",
                      italic=True, size=10)
        return
    doc.add_picture(str(img_path), width=width)
    cap_p = doc.add_paragraph(caption)
    cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_p.paragraph_format.space_after = Pt(8)
    for run in cap_p.runs:
        run.font.name = "Times New Roman"
        run.font.size = Pt(10)
        run.font.italic = True
        run.font.color.rgb = RGBColor(0x60, 0x60, 0x60)


def strip_inline_md(text: str) -> str:
    """Remove **bold**, *italic*, `code` markers from inline text."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*",     r"\1", text)
    text = re.sub(r"`(.+?)`",       r"\1", text)
    text = re.sub(r"\[(.+?)\]\(.+?\)", r"\1", text)  # links
    return text


# ─────────────────────────────────────────────────────────────────────────────
# Cover page
# ─────────────────────────────────────────────────────────────────────────────

def build_cover(doc: Document):
    doc.add_paragraph()
    doc.add_paragraph()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("DT098 – DIFFERENTIAL PRIVACY\nCHO THỐNG KÊ LOG BẢO MẬT")
    run.font.name = "Times New Roman"
    run.font.size = Pt(20)
    run.font.bold = True
    run.font.color.rgb = RGBColor(0x1F, 0x49, 0x7D)

    doc.add_paragraph()

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = sub.add_run("Báo cáo Thực nghiệm – Môn An Toàn Bảo Mật Thông Tin")
    r.font.name = "Times New Roman"
    r.font.size = Pt(14)
    r.font.italic = True

    doc.add_paragraph()

    info_lines = [
        ("Mã đề tài:", "DT098"),
        ("Bài báo tái lập:", "Jiang & Naumov (2025). De re/de dicto distinction: a logicians' perspective on data anonymity. Journal of Cybersecurity, 11(1), tyae025."),
        ("Dataset:", "UNSW-NB15 (synthetic, 50,000 × 11 cột, seed=42)"),
        ("Thực nghiệm:", "75 runs (3 mechanisms × 8 ε × 3 seeds + 3 baseline)"),
        ("Kết quả:", "5/5 success criteria PASS – ε* = 1.0"),
        ("Ngày:", "2026-10-16"),
    ]
    for label, value in info_lines:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r1 = p.add_run(f"{label} ")
        r1.font.name = "Times New Roman"; r1.font.size = Pt(12); r1.font.bold = True
        r2 = p.add_run(value)
        r2.font.name = "Times New Roman"; r2.font.size = Pt(12)

    doc.add_page_break()


# ─────────────────────────────────────────────────────────────────────────────
# Main build
# ─────────────────────────────────────────────────────────────────────────────

def build_doc():
    doc = Document()

    # Page margins
    section = doc.sections[0]
    section.page_width  = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin   = Cm(3)
    section.right_margin  = Cm(2)
    section.top_margin    = Cm(2.5)
    section.bottom_margin = Cm(2.5)

    # Default style
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)

    # Cover
    build_cover(doc)

    # ── Parse Markdown ────────────────────────────────────────────────────────
    md_text = REPORT_MD.read_text(encoding="utf-8")
    lines = md_text.split("\n")

    i = 0
    table_buffer: list[str] = []
    code_buffer: list[str] = []
    in_code = False

    while i < len(lines):
        line = lines[i]

        # Code block
        if line.strip().startswith("```"):
            if in_code:
                add_code_block(doc, "\n".join(code_buffer))
                code_buffer = []
                in_code = False
            else:
                in_code = True
            i += 1
            continue
        if in_code:
            code_buffer.append(line)
            i += 1
            continue

        # Table buffering
        if line.strip().startswith("|"):
            table_buffer.append(line)
            i += 1
            continue
        if table_buffer:
            add_table_from_md(doc, table_buffer)
            table_buffer = []

        # Headings
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            level = len(m.group(1))
            text  = strip_inline_md(m.group(2))
            add_heading(doc, text, level)
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^---+$", line.strip()):
            doc.add_paragraph("─" * 60)
            i += 1
            continue

        # Bullet list
        m = re.match(r"^[-*]\s+(.*)", line)
        if m:
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.left_indent = Cm(1)
            run = p.add_run(strip_inline_md(m.group(1)))
            set_font(run, size=11)
            i += 1
            continue

        # Numbered list
        m = re.match(r"^\d+\.\s+(.*)", line)
        if m:
            p = doc.add_paragraph(style="List Number")
            p.paragraph_format.left_indent = Cm(1)
            run = p.add_run(strip_inline_md(m.group(1)))
            set_font(run, size=11)
            i += 1
            continue

        # Empty line
        if not line.strip():
            doc.add_paragraph()
            i += 1
            continue

        # Normal paragraph
        text = strip_inline_md(line)
        if text.strip():
            add_paragraph(doc, text)
        i += 1

    # Flush remaining table
    if table_buffer:
        add_table_from_md(doc, table_buffer)

    # ── Chèn hình ảnh vào cuối báo cáo ───────────────────────────────────────
    doc.add_page_break()
    add_heading(doc, "Phụ lục D – Biểu đồ Thực nghiệm", level=1)

    figures = [
        (PLOTS_DIR / "fig1_noise_distributions.png",
         "Hình 1: Phân phối noise Laplace vs Gaussian tại ε = 0.1, 1.0, 10.0 (Δ=1)"),
        (PLOTS_DIR / "fig2_error_vs_epsilon.png",
         "Hình 2: Relative Error (%) vs ε (log scale) cho 4 queries – clipped tại 200%"),
        (PLOTS_DIR / "fig3_decision_stability.png",
         "Hình 3: Decision Stability Score và CI Width vs ε"),
        (PLOTS_DIR / "fig4_privacy_utility_tradeoff.png",
         "Hình 4: Privacy-Utility Trade-off (scatter – vùng tốt = góc dưới trái)"),
        (PLOTS_DIR / "fig5_ablation_per_query.png",
         "Hình 5: Ablation – Mean Relative Error per Query tại ε=1.0"),
    ]
    for path, caption in figures:
        add_image(doc, path, caption, width=Inches(5.8))
        doc.add_paragraph()

    add_heading(doc, "Phụ lục E – Biểu đồ EDA", level=1)

    eda_figures = [
        (EDA_DIR / "eda_category_distribution.png",
         "Hình EDA-1: Phân phối loại tấn công và Mean Severity trên tập train"),
        (EDA_DIR / "eda_sensitivity_analysis.png",
         "Hình EDA-2: Noise Scale (b = Δ/ε) theo ε cho 4 queries"),
        (EDA_DIR / "eda_snr_heatmap.png",
         "Hình EDA-3: SNR Heatmap – Attack Category × ε (Q1 COUNT query)"),
        (EDA_DIR / "eda_temporal_distribution.png",
         "Hình EDA-4: Alert Volume và Attack Ratio theo giờ trong ngày"),
    ]
    for path, caption in eda_figures:
        add_image(doc, path, caption, width=Inches(5.8))
        doc.add_paragraph()

    doc.save(OUTPUT_DOCX)
    print(f"[OK] Saved: {OUTPUT_DOCX}")
    print(f"     Size : {OUTPUT_DOCX.stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    build_doc()
