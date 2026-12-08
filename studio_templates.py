"""Reuse user-supplied Office formatting locally. Outputs remain editable drafts."""

from __future__ import annotations

import io
import re
import zipfile
from copy import deepcopy


def _open(suffix, raw):
    if suffix not in (".docx", ".pptx"):
        raise ValueError("请选择 Word 或 PowerPoint 模板")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) > 4096 or sum(i.file_size for i in z.infolist()) > 128 * 1024**2:
                raise ValueError("模板过大")
            if any(n.lower().endswith("vbaproject.bin") for n in z.namelist()):
                raise ValueError("不支持宏")
        if suffix == ".docx":
            from docx import Document

            return Document(io.BytesIO(raw))
        from pptx import Presentation

        return Presentation(io.BytesIO(raw))
    except ImportError:
        raise ValueError("模板功能需要 python-docx 和 python-pptx") from None
    except Exception:  # noqa: BLE001 - Office parsers expose many format-specific exceptions.
        raise ValueError("Office 模板无法读取，请检查格式、大小及是否含宏") from None


def _shapes(shapes):
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from _shapes(shape.shapes)
        else:
            yield shape


def _fonts(paragraphs):
    result = []
    for p in paragraphs:
        for run in p.runs:
            font = run.font
            name = font.name
            if hasattr(run._r, "rPr") and run._r.rPr is not None:
                for elem in run._r.rPr:
                    if elem.tag.endswith("}rFonts"):
                        name = next((v for k, v in elem.attrib.items() if k.endswith("}eastAsia")), name)
            size = f"{font.size.pt:g}pt" if font.size else ""
            value = " ".join(x for x in (name, size, "粗体" if font.bold else "") if x)
            if value and value not in result:
                result.append(value[:64])
            if len(result) >= 5:
                return result
    return result


def inspect_template(name, raw):
    word = name.lower().endswith(".docx")
    doc = _open(".docx" if word else ".pptx", raw)
    lines, details = [], []
    if word:
        paras = doc.paragraphs
        # Include text in tables, even when the template has no standalone paragraphs.
        for p in doc.element.body.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
            lines.append(
                "".join(
                    t.text or ""
                    for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
                )
            )
        details.append("Word")
        if doc.sections:
            s = doc.sections[0]
            if s.page_width and s.page_height:
                details.append(f"{s.page_width.mm:.0f}×{s.page_height.mm:.0f} mm")
            if s.left_margin and s.top_margin:
                details.append(f"左边距 {s.left_margin.mm:.1f} mm，上边距 {s.top_margin.mm:.1f} mm")
        details.extend(list(dict.fromkeys(p.style.name[:48] for p in paras if p.style))[:6])
        details.extend(_fonts(paras))
    else:
        details.extend(
            [
                "PowerPoint",
                f"{len(doc.slides)} 页",
                f"{doc.slide_width.mm:.0f}×{doc.slide_height.mm:.0f} mm",
            ]
        )
        paragraphs = []
        layouts = []
        for slide in doc.slides:
            layouts.append(slide.slide_layout.name[:48])
            for shape in _shapes(slide.shapes):
                if shape.has_text_frame:
                    lines.append(shape.text.replace("\v", "\n"))
                    paragraphs.extend(shape.text_frame.paragraphs)
                if shape.has_table:
                    lines.extend(cell.text for cell in shape.table.iter_cells())
        details.extend(list(dict.fromkeys(layouts))[:5])
        details.extend(_fonts(paragraphs))
    return "\n".join(lines).strip(), " · ".join(filter(None, details))


def _runs(paragraph, text, properties):
    """Keep template typography, but never carry a sample run's clickable links."""
    for index, segment in enumerate(re.split(r"\*\*([^*]+)\*\*", text)):
        if not segment:
            continue
        run = paragraph.add_run()
        if properties is not None:
            style = deepcopy(properties)
            for child in list(style):
                if child.tag.endswith(("}hlinkClick", "}hlinkMouseOver")):
                    style.remove(child)
            run._r.insert(0, style)
        if index % 2:
            run.font.bold = True
        run.text = segment


def _word(doc, text):
    from docx.oxml.ns import qn

    samples = {}
    for p in doc.paragraphs:
        style = p.style.name.lower() if p.style else ""
        key = style if style == "title" or style.startswith("heading ") else "body"
        if p.text.strip() and key not in samples:
            samples[key] = (deepcopy(p._p.pPr), deepcopy(p.runs[0]._r.rPr) if p.runs else None)
    body = doc.element.body
    for node in list(body):
        if node.tag != qn("w:sectPr"):
            body.remove(node)
    for line in text.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        key = "heading " + str(len(heading[1])) if heading else "body"
        if heading and key == "heading 1" and "title" in samples and not doc.paragraphs:
            key = "title"
        p = doc.add_paragraph()
        rp = None
        if key in samples:
            pp, rp = deepcopy(samples[key])
            if pp is not None:
                for section in list(pp.findall(qn("w:sectPr"))):
                    pp.remove(section)
                p._p.insert(0, pp)
        elif heading and key.title() in doc.styles:
            p.style = key.title()
        _runs(p, heading[2] if heading else line, rp)


def _fill(frame, lines):
    # Preserve paragraph and run typography while replacing all previous runs.
    first = frame.paragraphs[0]
    pp = deepcopy(first._p.pPr)
    rp = deepcopy(first.runs[0]._r.rPr) if first.runs else None
    frame.clear()
    for i, line in enumerate(lines):
        p = frame.add_paragraph() if i else frame.paragraphs[0]
        if i and pp is not None:
            p._p.insert(0, deepcopy(pp))
        _runs(p, line, rp)


def _slides(doc, text):
    pages = []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for group in re.split(r"(?m)^---[ \t]*$|(?=^#{1,6}[ \t]+)", text):
        lines = [s.strip() for s in group.splitlines() if s.strip()]
        if lines:
            pages.append([re.sub(r"^#{1,6}\s+", "", lines[0]), *lines[1:]])
    if not 1 <= len(pages) <= 200:
        raise ValueError("请提供 1 到 200 页内容，用 Markdown 标题或 --- 分页")
    slides = doc.slides
    layout = slides[min(1, len(slides) - 1)].slide_layout if slides else doc.slide_layouts[0]
    while len(slides) > len(pages):
        ref = slides._sldIdLst[-1]
        doc.part.drop_rel(ref.rId)
        slides._sldIdLst.remove(ref)
    while len(slides) < len(pages):
        slides.add_slide(layout)
    for slide, lines in zip(slides, pages):
        frames = []
        title = slide.shapes.title
        for shape in _shapes(slide.shapes):
            if shape.has_table:
                for cell in shape.table.iter_cells():
                    cell.text = ""
            if (
                shape.has_text_frame
                and (title is None or shape.shape_id != title.shape_id)
                and (shape.is_placeholder or shape.text.strip())
            ):
                frames.append(shape)
        if title is None and frames:
            title = frames.pop(0)

        def box(top, height, slide=slide):
            return slide.shapes.add_textbox(
                int(doc.slide_width * 0.08),
                int(doc.slide_height * top),
                int(doc.slide_width * 0.84),
                int(doc.slide_height * height),
            )

        title = title if title is not None else box(0.08, 0.16)
        _fill(title.text_frame, lines[:1])
        if len(lines) > 1:
            target = (
                max(frames, key=lambda s: (s.width or 0) * (s.height or 0)) if frames else box(0.28, 0.62)
            )
            if target in frames:
                frames.remove(target)
            _fill(target.text_frame, lines[1:])
            target.text_frame.word_wrap = True
        for shape in frames:
            shape.text_frame.clear()
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            slide.notes_slide.notes_text_frame.clear()


def render(suffix, raw, text):
    doc = _open(suffix, raw)
    try:
        (_word if suffix == ".docx" else _slides)(doc, text)
        # The source preview can still show the original cover in File Explorer.
        package = doc.part.package
        relationships = package.rels if suffix == ".docx" else package._rels
        for key, rel in list(relationships.items()):
            if rel.reltype.endswith("/thumbnail"):
                relationships.pop(key)
        out = io.BytesIO()
        doc.save(out)
        return out.getvalue()
    except ValueError:
        raise
    except Exception:  # noqa: BLE001 - Office parsers expose many format-specific exceptions.
        raise ValueError("无法套用该模板，请尝试结构更简单的模板") from None
