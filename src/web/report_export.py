"""Deterministic export of saved answers to editable Word documents.

This module never calls a model, database connector, remote image, or browser.
Markdown is parsed into document structure rather than copied as literal markup.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import re
import unicodedata

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from markdown_it import MarkdownIt

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CHINESE_TZ = timezone(timedelta(hours=8))


def _text(value) -> str:
    # XML 1.0 does not permit most control characters.
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", str(value or ""))


def _plain(tokens):
    return "".join(token.content for token in tokens or []
                   if token.type in {"text", "code_inline"})


def _font(style, size, bold=False):
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string("1D2129")
    style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")


def _document():
    doc = Document()
    # Some bundled/default Word templates put a decorative rule under Title.
    # Remove inherited paragraph borders so exports have the same clean hierarchy.
    for border in list(doc.styles.element.xpath(".//w:pBdr")):
        border.getparent().remove(border)
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = Inches(.75)
    section.left_margin = section.right_margin = Inches(.8)
    _font(doc.styles["Normal"], 11)
    normal = doc.styles["Normal"].paragraph_format
    normal.line_spacing, normal.space_after = 1.3, Pt(6)
    _font(doc.styles["Title"], 20, True)
    doc.styles["Title"].paragraph_format.space_after = Pt(12)
    for level, size in [(1, 15), (2, 13), (3, 12), (4, 11)]:
        style = doc.styles[f"Heading {level}"]
        _font(style, size, True)
        style.paragraph_format.space_before = Pt(14)
        style.paragraph_format.space_after = Pt(7)
        style.paragraph_format.keep_with_next = True
    doc.core_properties.author = "知问"
    doc.core_properties.last_modified_by = "知问"
    doc.core_properties.comments = ""
    return doc


def _inline(paragraph, tokens):
    bold = italic = strike = 0
    for token in tokens or []:
        if token.type in {"strong_open", "strong_close"}:
            bold += 1 if token.type.endswith("open") else -1
        elif token.type in {"em_open", "em_close"}:
            italic += 1 if token.type.endswith("open") else -1
        elif token.type in {"s_open", "s_close"}:
            strike += 1 if token.type.endswith("open") else -1
        elif token.type in {"text", "code_inline", "softbreak", "hardbreak"}:
            content = " " if token.type == "softbreak" else "\n" if token.type == "hardbreak" else token.content
            run = paragraph.add_run(_text(content))
            # Leave unset properties inherited from headings and table headers.
            if bold:
                run.bold = True
            if italic:
                run.italic = True
            if strike:
                run.font.strike = True
            if token.type == "code_inline":
                run.font.name = "Consolas"
                run.font.size = Pt(10)
        # Link labels remain editable text. Do not add remote relationships or images.
        # Raw HTML, image tags and their URLs are never fetched or embedded.


def _numbering(doc, ordered, start, level):
    numbering = doc.part.numbering_part.element
    abstract_ids = [int(node.get(qn("w:abstractNumId"))) for node in numbering.findall(qn("w:abstractNum"))]
    abstract_id = max(abstract_ids, default=-1) + 1
    abstract = OxmlElement("w:abstractNum")
    abstract.set(qn("w:abstractNumId"), str(abstract_id))
    lvl = OxmlElement("w:lvl")
    lvl.set(qn("w:ilvl"), str(level))
    for tag, value in [("start", start), ("numFmt", "decimal" if ordered else "bullet"),
                       ("lvlText", f"%{level + 1}." if ordered else "•")]:
        child = OxmlElement("w:" + tag)
        child.set(qn("w:val"), str(value))
        lvl.append(child)
    ppr, indent = OxmlElement("w:pPr"), OxmlElement("w:ind")
    indent.set(qn("w:left"), str(360 * (level + 1)))
    indent.set(qn("w:hanging"), "280")
    ppr.append(indent)
    lvl.append(ppr)
    abstract.append(lvl)
    numbering.append(abstract)
    return numbering.add_num(abstract_id).numId


def _table(doc, tokens):
    rows, current, cell = [], None, None
    for token in tokens:
        if token.type == "tr_open":
            current = []
            rows.append(current)
        elif token.type in {"th_open", "td_open"}:
            cell = []
            current.append(cell)
        elif token.type == "inline" and cell is not None:
            cell.extend(token.children or [])
    columns = max((len(row) for row in rows), default=0)
    if not columns:
        return
    if columns > 20 or len(rows) * columns > 6000:
        raise ValueError("报告表格过大，请缩小导出范围。")
    table = doc.add_table(rows=len(rows), cols=columns)
    table.autofit = False
    table.style = "Table Grid"
    # Use content-aware widths with capped weights: long narrative cells can wrap.
    weights = []
    for index in range(columns):
        contents = [_plain(row[index]) for row in rows if index < len(row)]
        weight = max((sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in value)
                      for value in contents), default=4)
        weights.append(max(6, min(24, weight)))
    available = 6.9
    for index, weight in enumerate(weights):
        table.columns[index].width = Inches(available * weight / sum(weights))
    borders = OxmlElement("w:tblBorders")
    for edge in ["top", "left", "bottom", "right", "insideH", "insideV"]:
        border = OxmlElement("w:" + edge)
        for key, value in [("val", "single"), ("sz", "4"), ("color", "D9D9D9")]:
            border.set(qn("w:" + key), value)
        borders.append(border)
    table._tbl.tblPr.append(borders)
    for row_index, row in enumerate(table.rows):
        if row_index == 0:
            row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
        for column, word_cell in enumerate(row.cells):
            word_cell.width = table.columns[column].width
            word_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            properties = word_cell._tc.get_or_add_tcPr()
            margins = OxmlElement("w:tcMar")
            for edge, value in [("top", "90"), ("bottom", "90"), ("left", "110"), ("right", "110")]:
                margin = OxmlElement("w:" + edge)
                margin.set(qn("w:w"), value)
                margin.set(qn("w:type"), "dxa")
                margins.append(margin)
            properties.append(margins)
            if row_index == 0:
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "EAF0FA")
                properties.append(shade)
            paragraph = word_cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.2
            paragraph.paragraph_format.keep_with_next = row_index == 0
            contents = rows[row_index][column] if column < len(rows[row_index]) else []
            plain = _plain(contents)
            if row_index == 0:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif re.fullmatch(r"[\s\d,.%+−\-()￥¥元万亿]+", plain):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            _inline(paragraph, contents)
            for run in paragraph.runs:
                run.font.size = Pt(10.5)
                if row_index == 0:
                    run.bold = True
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)
    spacer.paragraph_format.line_spacing = 0.3


def export_docx(report: dict) -> tuple[bytes, str]:
    content = report["content"]
    if len(content) > 200000:
        raise ValueError("报告内容过长，请缩小导出范围。")
    parser = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
    tokens = parser.parse(content)
    doc = _document()
    title_token = 1 if tokens and tokens[0].type == "heading_open" else None
    title = (_plain(tokens[title_token].children) if title_token is not None else report.get("title")) or "知识问答报告"
    doc.core_properties.title = _text(title)
    doc.add_paragraph(_text(title), "Title")
    # Stable metadata comes from the saved answer, never a fresh database snapshot.
    if report.get("created_at"):
        try:
            created = datetime.fromisoformat(report["created_at"])
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            doc.core_properties.created = doc.core_properties.modified = created
        except ValueError:
            pass
    base_heading = int(tokens[0].tag[1:]) if title_token is not None else 0
    index, paragraph, lists, item_first, quote_depth = 0, None, [], [], 0
    while index < len(tokens):
        token = tokens[index]
        if title_token is not None and index == 0:
            index = 3  # The first heading is the document title, not duplicated in the body.
            continue
        if token.type == "table_open":
            end = next(i for i in range(index + 1, len(tokens)) if tokens[i].type == "table_close")
            _table(doc, tokens[index:end + 1])
            index = end + 1
            continue
        if token.type in {"bullet_list_open", "ordered_list_open"}:
            level = min(len(lists), 8)
            num_id = _numbering(doc, token.type == "ordered_list_open", token.attrGet("start") or 1, level)
            lists.append((num_id, level))
        elif token.type in {"bullet_list_close", "ordered_list_close"}:
            lists.pop()
        elif token.type == "list_item_open":
            item_first.append(True)
        elif token.type == "list_item_close":
            item_first.pop()
        elif token.type == "blockquote_open":
            quote_depth += 1
        elif token.type == "blockquote_close":
            quote_depth -= 1
        elif token.type in {"paragraph_open", "heading_open"}:
            if token.type == "heading_open":
                level = min(4, max(1, int(token.tag[1:]) - base_heading))
                paragraph = doc.add_paragraph(style=f"Heading {level}")
            else:
                paragraph = doc.add_paragraph()
            if lists and item_first and item_first[-1]:
                num_id, level = lists[-1]
                pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
                pr.get_or_add_ilvl().val, pr.get_or_add_numId().val = level, num_id
                item_first[-1] = False
            elif lists:
                paragraph.paragraph_format.left_indent = Inches(.25 * len(lists))
            if quote_depth:
                paragraph.paragraph_format.left_indent = Inches(.2 * quote_depth)
        elif token.type == "inline":
            if paragraph is None:
                paragraph = doc.add_paragraph()
            _inline(paragraph, token.children)
        elif token.type in {"paragraph_close", "heading_close"}:
            paragraph = None
        elif token.type in {"fence", "code_block"}:
            p = doc.add_paragraph()
            run = p.add_run(_text(token.content.rstrip("\n")))
            run.font.name, run.font.size = "Consolas", Pt(9.5)
        index += 1
    referenced = {int(number) for token in tokens if token.type == "inline"
                  for child in (token.children or []) if child.type == "text"
                  for number in re.findall(r"\[(\d+)\]", child.content)}
    sources = report.get("sources", [])
    if referenced:
        sources = [source for order, source in enumerate(sources, 1)
                   if source.get("index", order) in referenced]
    if sources:
        doc.add_heading("引用说明", level=1)
        for order, source in enumerate(sources, 1):
            number = source.get("index", order)
            name = str(source.get("file_name") or source.get("source") or "参考资料").replace("\\", "/").rsplit("/", 1)[-1]
            if source.get("page") is not None:
                name += f"，第 {source['page']} 页"
            p = doc.add_paragraph()
            p.paragraph_format.keep_with_next = True
            p.add_run(_text(f"[{number}] {name}")).bold = True
            if source.get("kind") == "sql":
                description = "数据库只读查询结果"
                stamp = source.get("queried_at")
                if stamp:
                    try:
                        stamp = datetime.fromisoformat(stamp).astimezone(CHINESE_TZ).strftime("%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        stamp = ""
                    if stamp:
                        description += f"；查询时间：{stamp}（北京时间）"
                description += f"；返回 {source.get('row_count', len(source.get('rows', [])))} 行"
                description += "；结果已截断，不能作为完整分析依据。" if source.get("truncated") else "；查询结果完整。"
            else:
                snippet = str(source.get("text_snippet") or "")
                description = snippet[:160] + ("…" if len(snippet) > 160 else "")
            doc.add_paragraph(_text(description or "未提供资料摘要。"))
    output = BytesIO()
    doc.save(output)
    safe_title = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", title).strip(" .")[:80] or "知识问答报告"
    return output.getvalue(), f"{safe_title}-{report['id']}.docx"
