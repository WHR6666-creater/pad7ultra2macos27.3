"""Rebuild public fixtures locally. Optional libraries are only needed for rebuilding."""
from __future__ import annotations

import argparse
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/"build/app-session"
DEST = ROOT/"fixtures/app-session"
TITLE = "湖畔阅读笔记"
PAGES = (
    ("清晨的水色", "天刚亮，石阶上还挂着水珠。风从芦苇丛里穿过，湖面浮起一道银线。",
     "第一处标记在木桥旁。观察第一组柱形，比较清晨三个时段的记录。", (4, 7, 5)),
    ("午后的风向", "阳光照在白色的船帆上。起初，帆影向东移动，几分钟后又慢慢转向了北岸。",
     "第二处标记在凉亭下。看一看哪一段的记录最多，再将它与前一页对照。", (8, 5, 3)),
    ("傍晚的回声", "夕阳落到山后，远处传来两声短笛。等最后一只水鸟飞过，湖面又安静下来。",
     "第三处标记在小码头。读完图表后，回到第一页，找一找木桥的位置。", (3, 6, 9)),
)
EDIT = "湖畔微风，水面平静。"
MARKER = "补记"
CAPTION = "图 1   各时段记录次数"
NOTE = "本页为虚构的本地测试材料，图表与文字均为自编。"
LABELS = ("前段", "中段", "后段")
DARK, INK, MUTED, ACCENT = "163446", "263C48", "485F6B", "146F71"


def rows(i):
    title, body, line, values = PAGES[i]
    return (f"{TITLE}   /   0{i+1}     共 3 页", title, body, line,
            CAPTION.replace("1", str(i+1)), LABELS, tuple(f"{n} 次" for n in values),
            MARKER, NOTE)


def chart(values):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (1350, 396), "white")
    draw = ImageDraw.Draw(image)
    for y in (32, 116, 200, 284, 368):
        draw.line([(0, y), (1349, y)], fill="#DCe5e8", width=3)
    for x, n in zip((225, 675, 1125), values):
        draw.rectangle((x-92, 368-33*n, x+92, 367), fill="#"+(ACCENT if n == max(values) else "7CA3B3"))
    draw.line([(0, 368), (1349, 368)], fill="#86A2AC", width=4)
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def word():
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    doc = Document()
    props = doc.core_properties
    props.title, props.author, props.last_modified_by = TITLE, "", ""
    props.created = props.modified = datetime(2000, 1, 1)
    props.comments = ""
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Inches(1)
    for style in ("Normal", "Heading 1", "Heading 2", "Caption"):
        font = doc.styles[style].font
        font.name, font.size = "Times New Roman", Pt(12)
        names = doc.styles[style].element.rPr.rFonts
        for key in list(names.attrib):
            if "theme" in key.lower():
                del names.attrib[key]
        names.set(qn("w:eastAsia"), "PingFang SC")

    def paragraph(text, size=12, color=INK, style="Normal", before=0, after=10, new=False):
        p = doc.add_paragraph(style=style)
        fmt = p.paragraph_format
        fmt.space_before, fmt.space_after = Pt(before), Pt(after)
        fmt.page_break_before = new
        fmt.line_spacing = Pt(max(18, size+8))
        run = p.add_run(text)
        run.font.size, run.font.color.rgb = Pt(size), RGBColor.from_string(color)
        run.font.italic = False
        return p

    for i in range(3):
        head, title, body, line, caption, labels, counts, mark, note = rows(i)
        paragraph(head, 11, ACCENT, new=(i > 0))
        paragraph(title, 22, DARK, "Heading 1", after=17)
        paragraph(body)
        paragraph(line)
        paragraph(caption, 11, MUTED, "Caption", before=10, after=4)
        doc.add_picture(BytesIO(chart(PAGES[i][3])), width=Inches(6.5))
        p = doc.paragraphs[-1]
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        table = doc.add_table(rows=2, cols=3)
        table.autofit = False
        for r, values in enumerate((labels, counts)):
            for c, value in enumerate(values):
                cell = table.cell(r, c)
                cell.width = Inches(6.5/3)
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_after = Pt(3)
                run = p.add_run(value)
                run.font.size = Pt(11)
                run.font.color.rgb = RGBColor.from_string((MUTED, DARK)[r])
                run.font.bold = bool(r)
        paragraph(mark, 14, DARK, "Heading 2", before=18)
        paragraph("__________" * 5, 11, "96AFBA", after=15)
        paragraph(note, 10, MUTED)
    raw = BytesIO()
    doc.save(raw)
    # Remove the stock thumbnail and template history. Keep internal relationships only.
    from lxml import etree as xml
    with ZipFile(raw) as src, ZipFile(DEST/"lake.docx", "w") as dst:
        for name in sorted(src.namelist()):
            if name == "docProps/thumbnail.jpeg":
                continue
            part = src.read(name)
            if name in ("_rels/.rels", "docProps/app.xml"):
                tree = xml.fromstring(part)
                for element in list(tree):
                    if element.get("Target", "").endswith("thumbnail.jpeg"):
                        tree.remove(element)
                    elif element.tag.endswith(("}Company", "}Template", "}Manager")):
                        element.text = ""
                part = xml.tostring(tree, encoding="UTF-8", xml_declaration=True, standalone=True)
            dst.writestr(ZipInfo(name, (2000, 1, 1, 0, 0, 0)), part, ZIP_DEFLATED)


def subset(font):
    from fontTools.ttLib import TTFont
    from fontTools import subset
    from fontTools.varLib.instancer import instantiateVariableFont
    face = TTFont(font, recalcTimestamp=False)
    if face["OS/2"].fsType or face["name"].getDebugName(1) != "Noto Sans SC":
        raise ValueError("Noto Sans SC with permitted embedding required")
    glyphs = "".join("".join(v) for i in range(3) for v in rows(i))+"0123456789_"
    if set(map(ord, glyphs)) - set(face.getBestCmap()):
        raise ValueError("CJK glyph coverage incomplete")
    opt = subset.Options()
    opt.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
    reducer = subset.Subsetter(options=opt)
    reducer.populate(text=glyphs)
    reducer.subset(face)
    instantiateVariableFont(face, {"wght": 400}, inplace=True)
    face.save(BUILD/"NotoSansSC-subset.ttf")


def pdf():
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.utils import ImageReader
    pdfmetrics.registerFont(TTFont("Lake", str(BUILD/"NotoSansSC-subset.ttf")))
    doc = canvas.Canvas(str(DEST/"lake.pdf"), pagesize=(612, 792), invariant=1, pageCompression=1)
    doc.setTitle(TITLE)
    doc.setAuthor("")
    doc.setCreator("O80 offline sample")

    def text(x, y, value, size=12, color=INK, centered=False):
        doc.setFillColor("#"+color)
        doc.setFont("Lake", size)
        (doc.drawCentredString if centered else doc.drawString)(x, y, value)

    for i in range(3):
        head, title, body, line, caption, labels, counts, mark, note = rows(i)
        text(72, 704, head, 11, ACCENT)
        text(72, 652, title, 22, DARK)
        for y, value in ((609, body), (551, line)):
            if pdfmetrics.stringWidth(value, "Lake", 12) > 468:
                raise ValueError("Line wider than the live area")
            text(72, y, value)
        text(72, 474, caption, 11, MUTED)
        doc.drawImage(ImageReader(BytesIO(chart(PAGES[i][3]))), 72, 320, width=468, height=137)
        for x, label, n in zip((150, 306, 462), labels, counts):
            text(x, 304, label, 11, MUTED, True)
            text(x, 281, n, 12, DARK, True)
        text(72, 224, mark, 14, DARK)
        doc.setStrokeColor("#96AFBA")
        doc.line(72, 179, 540, 179)
        text(72, 96, note, 10, MUTED)
        doc.showPage()
    doc.save()


def check():
    import fitz
    doc = fitz.open(DEST/"lake.pdf")
    if len(doc) != 3:
        raise ValueError("PDF pages")
    for i, page in enumerate(doc):
        text = "".join(page.get_text().split())
        if not all("".join("".join(v).split()) in text for v in rows(i)[:5]) or len(page.get_images()) != 1:
            raise ValueError("PDF text/image")
        page.get_pixmap(matrix=fitz.Matrix(1.1, 1.1)).save(BUILD/f"page-{i+1}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--subset", type=Path)
    group.add_argument("--documents", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.subset:
        subset(args.subset)
    elif args.documents:
        word()
        pdf()
    else:
        check()


if __name__ == "__main__":
    main()
