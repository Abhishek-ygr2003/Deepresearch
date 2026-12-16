"""Export the Markdown research report to portable document formats."""

from __future__ import annotations

import io
import re
from html import escape
from typing import Any, Literal

ExportFormat = Literal["pdf", "docx", "pptx"]


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", text)
    return re.sub(r"`([^`]+)`", r"\1", text).strip()


def _pdf_safe(text: str) -> str:
    replacements = str.maketrans({
        "₹": "INR ",
        "–": "-",
        "—": " - ",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        "·": " | ",
        "…": "...",
    })
    return text.translate(replacements).encode("ascii", "replace").decode("ascii")


def _blocks(markdown: str) -> list[tuple[str, Any]]:
    lines = markdown.splitlines()
    result: list[tuple[str, Any]] = []
    paragraph: list[str] = []
    index = 0

    def flush_paragraph() -> None:
        if paragraph:
            result.append(("paragraph", _plain(" ".join(paragraph))))
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            flush_paragraph()
            result.append(("heading", (len(heading.group(1)), _plain(heading.group(2)))))
        elif line.strip().startswith("|") and line.strip().endswith("|"):
            flush_paragraph()
            rows = []
            while index < len(lines):
                row = lines[index].strip()
                if not (row.startswith("|") and row.endswith("|")):
                    break
                cells = [cell.strip() for cell in row.strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                    rows.append([_plain(cell) for cell in cells])
                index += 1
            result.append(("table", rows))
            continue
        elif re.match(r"^\s*[-*]\s+", line):
            flush_paragraph()
            items = []
            while index < len(lines) and re.match(r"^\s*[-*]\s+", lines[index]):
                items.append(_plain(re.sub(r"^\s*[-*]\s+", "", lines[index])))
                index += 1
            result.append(("list", items))
            continue
        elif not line.strip():
            flush_paragraph()
        else:
            paragraph.append(line.strip())
        index += 1
    flush_paragraph()
    return result


def _to_pdf(markdown: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        ListFlowable,
        ListItem,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    output = io.BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=22, leading=27, alignment=TA_CENTER, textColor=colors.HexColor("#183d36"),
        spaceAfter=18,
    ))
    styles.add(ParagraphStyle(
        name="ReportBody", parent=styles["BodyText"], fontSize=9.5, leading=14,
        spaceAfter=8, splitLongWords=True,
    ))
    styles.add(ParagraphStyle(
        name="ReportTable", parent=styles["BodyText"], fontSize=7.5, leading=10,
        splitLongWords=True,
    ))
    doc = SimpleDocTemplate(
        output, pagesize=letter, rightMargin=0.65 * inch, leftMargin=0.65 * inch,
        topMargin=0.7 * inch, bottomMargin=0.65 * inch, title="Cited research report",
    )
    story = []
    first_heading = True
    for kind, value in _blocks(markdown):
        if kind == "heading":
            level, text = value
            if level == 1 and not first_heading:
                story.append(PageBreak())
            story.append(Paragraph(
                escape(_pdf_safe(text)),
                styles["ReportTitle" if level == 1 else f"Heading{level}"],
            ))
            first_heading = False
        elif kind == "paragraph":
            story.append(Paragraph(escape(_pdf_safe(value)), styles["ReportBody"]))
        elif kind == "list":
            story.append(ListFlowable(
                [ListItem(Paragraph(escape(_pdf_safe(item)), styles["ReportBody"])) for item in value],
                bulletType="bullet", leftIndent=18, bulletFontSize=7,
            ))
            story.append(Spacer(1, 5))
        elif kind == "table" and value:
            rows = [
                [Paragraph(escape(_pdf_safe(cell)), styles["ReportTable"]) for cell in row]
                for row in value
            ]
            available_width = letter[0] - 1.3 * inch
            table = Table(
                rows, colWidths=[available_width / len(rows[0])] * len(rows[0]),
                repeatRows=1, hAlign="LEFT",
            )
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183d36")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#aab8b4")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.white, colors.HexColor("#f1f5f3")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.extend([table, Spacer(1, 8)])

    def footer(canvas, document) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#60716c"))
        canvas.drawString(
            0.65 * inch, 0.35 * inch, _pdf_safe("DeepResearch · Evidence-led report")
        )
        canvas.drawRightString(7.85 * inch, 0.35 * inch, str(document.page))
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def _to_docx(markdown: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.7)
    section.bottom_margin = Inches(0.7)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)
    normal = document.styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(41, 54, 51)
    title_written = False

    for kind, value in _blocks(markdown):
        if kind == "heading":
            level, text = value
            heading_level = min(level, 3)
            paragraph = document.add_heading(text, level=heading_level)
            if level == 1 and not title_written:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                title_written = True
        elif kind == "paragraph":
            document.add_paragraph(value)
        elif kind == "list":
            for item in value:
                document.add_paragraph(item, style="List Bullet")
        elif kind == "table" and value:
            table = document.add_table(rows=0, cols=len(value[0]))
            table.style = "Light Shading Accent 1"
            for row in value:
                cells = table.add_row().cells
                for cell, text in zip(cells, row, strict=False):
                    cell.text = text
    footer = section.footer.paragraphs[0]
    footer.text = "DeepResearch · Evidence-led report"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _to_pptx(markdown: str) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt

    blocks = _blocks(markdown)
    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    title_text = next(
        (value[1] for kind, value in blocks if kind == "heading" and value[0] == 1),
        "Cited research report",
    )
    question = next(
        (value.split(":", 1)[1].strip() for kind, value in blocks
         if kind == "paragraph" and value.startswith("Question:")),
        "",
    )
    cover = presentation.slides.add_slide(presentation.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = RGBColor(20, 45, 40)
    title = cover.shapes.add_textbox(Inches(0.8), Inches(1.6), Inches(11.7), Inches(1.2)).text_frame
    title.text = _plain(title_text)
    title.paragraphs[0].font.size = Pt(32)
    title.paragraphs[0].font.bold = True
    title.paragraphs[0].font.color.rgb = RGBColor(232, 243, 238)
    subtitle = cover.shapes.add_textbox(Inches(0.85), Inches(3.0), Inches(11.5), Inches(2.2)).text_frame
    subtitle.word_wrap = True
    subtitle.text = question or "Evidence-led research report"
    subtitle.paragraphs[0].font.size = Pt(20)
    subtitle.paragraphs[0].font.color.rgb = RGBColor(187, 217, 202)
    cover.shapes.add_textbox(Inches(0.85), Inches(6.6), Inches(10), Inches(0.35)).text_frame.text = "DeepResearch · Local evidence synthesis"

    sections: list[tuple[str, list[tuple[str, bool]]]] = []
    current_title = ""
    current_items: list[tuple[str, bool]] = []
    for kind, value in blocks:
        if kind == "heading" and value[0] <= 2:
            if current_title:
                if current_title != title_text:
                    sections.append((current_title, current_items))
            current_title = value[1]
            current_items = []
        elif kind == "heading":
            current_items.append((value[1], False))
        elif kind == "paragraph":
            current_items.append((value, False))
        elif kind == "list":
            current_items.extend((item, True) for item in value)
        elif kind == "table":
            current_items.extend((" | ".join(row), False) for row in value)
    if current_title and current_title != title_text:
        sections.append((current_title, current_items))

    for section_title, items in sections:
        chunks = [items[i:i + 6] for i in range(0, len(items), 6)] or [[]]
        for chunk_index, chunk in enumerate(chunks):
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            heading = section_title if chunk_index == 0 else f"{section_title} (continued)"
            title_box = slide.shapes.add_textbox(Inches(0.65), Inches(0.35), Inches(12), Inches(0.75))
            title_frame = title_box.text_frame
            title_frame.text = heading
            title_frame.paragraphs[0].font.size = Pt(26)
            title_frame.paragraphs[0].font.bold = True
            title_frame.paragraphs[0].font.color.rgb = RGBColor(24, 61, 54)
            body_box = slide.shapes.add_textbox(Inches(0.8), Inches(1.35), Inches(11.8), Inches(5.55))
            body = body_box.text_frame
            body.word_wrap = True
            body.vertical_anchor = MSO_ANCHOR.TOP
            for item_index, (item, is_list_item) in enumerate(chunk):
                paragraph = body.paragraphs[0] if item_index == 0 else body.add_paragraph()
                paragraph.text = f"• {item}" if is_list_item else item
                paragraph.level = 0
                paragraph.font.size = Pt(16 if len(item) < 280 else 13)
                paragraph.font.color.rgb = RGBColor(47, 59, 55)
                paragraph.space_after = Pt(12)
                paragraph.alignment = PP_ALIGN.LEFT
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue()


def export_report(markdown: str, file_format: ExportFormat) -> tuple[bytes, str]:
    if file_format == "pdf":
        return _to_pdf(markdown), "application/pdf"
    if file_format == "docx":
        return _to_docx(markdown), (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
    if file_format == "pptx":
        return _to_pptx(markdown), (
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        )
    raise ValueError(f"unsupported export format: {file_format}")
