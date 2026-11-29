"""Convert report/report.md into a Word file (report/report.docx), with no third-party packages.

    .venv/bin/python scripts/report_to_docx.py [report/report.md] [-o report/report.docx]

Handles the Markdown the report uses: a title, the author block, ## and ### headings, paragraphs,
bullet lists (two levels), numbered lists, pipe tables, images (embedded, scaled to the text
width), an italic figure caption, inline **bold**, *italic*, `code` and [links](url). HTML
comments (the report's source notes) are left out. US Letter, 1-inch margins, 11 pt body text,
page numbers in the footer.
"""

from __future__ import annotations

import argparse
import re
import struct
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
TEXT_WIDTH = 9360  # DXA (6.5 in) between 1-inch margins on US Letter
EMU_PER_INCH = 914400
FONT = "Calibri"
MONO = "Consolas"

# --- inline formatting --------------------------------------------------------------------------

_INLINE = re.compile(r"(\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)"
                     r"|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*]))")


def run(text: str, bold=False, italic=False, mono=False, size=None, color=None) -> str:
    """One <w:r> with the given formatting."""
    props = []
    if mono:
        props.append(f'<w:rFonts w:ascii="{MONO}" w:hAnsi="{MONO}" w:cs="{MONO}"/>')
    if bold:
        props.append("<w:b/>")
    if italic:
        props.append("<w:i/>")
    if color:
        props.append(f'<w:color w:val="{color}"/>')
    if size:
        props.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
    rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def inline(text: str, bold=False, italic=False, size=None) -> str:
    """Runs for a line of Markdown with **bold**, *italic*, `code` and [links](url)."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append(run(text[pos:m.start()], bold, italic, size=size))
        if m.group(2) is not None:
            out.append(inline(m.group(2), True, italic, size))
        elif m.group(3) is not None:
            out.append(run(m.group(3), bold, italic, mono=True, size=size))
        elif m.group(4) is not None:
            out.append(run(m.group(4), bold, italic, size=size))
        else:
            out.append(inline(m.group(6), bold, True, size))
        pos = m.end()
    if pos < len(text):
        out.append(run(text[pos:], bold, italic, size=size))
    return "".join(out)


def para(runs: str, style: str | None = None, extra: str = "") -> str:
    """One <w:p> with an optional style and extra paragraph properties."""
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{runs}</w:p>"


# --- images ---------------------------------------------------------------------------------------


def png_size(data: bytes) -> tuple[int, int, float]:
    """Width, height and DPI of a PNG (DPI from pHYs, else 96)."""
    w, h = struct.unpack(">II", data[16:24])
    dpi = 96.0
    i = data.find(b"pHYs")
    if i > 0:
        ppu_x, _, unit = struct.unpack(">IIB", data[i + 4:i + 13])
        if unit == 1 and ppu_x:
            dpi = ppu_x * 0.0254
    return w, h, dpi


def image_xml(rid: str, idx: int, data: bytes, alt: str) -> str:
    """An inline picture scaled to fit the text width."""
    w, h, _ = png_size(data)
    max_w = TEXT_WIDTH / 1440 * EMU_PER_INCH
    cx = int(max_w)
    cy = int(max_w * h / w)
    max_h = 7.5 * EMU_PER_INCH
    if cy > max_h:
        cx, cy = int(cx * max_h / cy), int(max_h)
    alt = escape(alt, {'"': "&quot;"})
    return (
        '<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{idx}" name="Figure {idx}" descr="{alt}"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{idx}" name="image{idx}.png" descr="{alt}"/>'
        '<pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rid}"/>'
        '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
    )


# --- tables ---------------------------------------------------------------------------------------


def split_row(line: str) -> list[str]:
    """Cells of a Markdown pipe-table row."""
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table_xml(rows: list[list[str]]) -> str:
    """A table with a shaded header row (none if the header is blank); column widths follow each
    column's longest text; tables of up to 15 rows are kept on one page."""
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    has_header = any(c.strip() for c in rows[0])
    if not has_header:
        rows = rows[1:]
    keep = len(rows) <= 15
    plain = [[re.sub(r"[*`]", "", c) for c in r] for r in rows]
    # each column: its longest word (it must fit) plus its average text length
    weights = [max(max(len(word) for word in (r[j].split() or [""])) for r in plain) * 0.8 +
               sum(len(r[j]) for r in plain) / len(plain) for j in range(n)]
    total = sum(weights) or 1
    widths = [max(int(TEXT_WIDTH * w / total), 900) for w in weights]
    widths[-1] += TEXT_WIDTH - sum(widths)
    size = 18 if n >= 4 else 19  # 9 / 9.5 pt
    border = '<w:{0} w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    borders = "".join(border.format(s) for s in ("top", "left", "bottom", "right", "insideH",
                                                 "insideV"))
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="{TEXT_WIDTH}" w:type="dxa"/>'
           f'<w:tblBorders>{borders}</w:tblBorders><w:tblLayout w:type="fixed"/>'
           '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/>'
           '<w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar>'
           '</w:tblPr><w:tblGrid>' + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) +
           "</w:tblGrid>"]
    for i, r in enumerate(rows):
        header = has_header and i == 0
        keep_next = '<w:keepNext/>' if keep and i < len(rows) - 1 else ""
        trpr = "<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>" if header else \
            "<w:trPr><w:cantSplit/></w:trPr>"
        cells = []
        for j, c in enumerate(r):
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="E7EEF7"/>' if header else ""
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{widths[j]}" w:type="dxa"/>{shade}</w:tcPr>'
                         + para(inline(c, bold=header, size=size), "TableText", keep_next)
                         + "</w:tc>")
        out.append(f"<w:tr>{trpr}{''.join(cells)}</w:tr>")
    out.append("</w:tbl>")
    return "".join(out) + para("", "AfterTable")


# --- document -------------------------------------------------------------------------------------


def convert(md_path: Path, out_path: Path) -> None:
    """Build the .docx."""
    text = re.sub(r"<!--.*?-->", "", md_path.read_text(), flags=re.S)
    lines = text.splitlines()
    body: list[str] = []
    media: list[tuple[str, bytes]] = []
    lists: list[int] = [0]  # numIds of ordered lists (each restarts at 1)
    i, title_done, in_front = 0, False, True

    def flush(buf: list[str]):
        if buf:
            body.append(para(inline(" ".join(s.strip() for s in buf)), "Body"))
            buf.clear()

    buf: list[str] = []
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush(buf)
            i += 1
            continue
        if line.startswith("# ") and not title_done:
            flush(buf)
            body.append(para(inline(line[2:].strip()), "Title"))
            title_done = True
        elif line.startswith("## "):
            flush(buf)
            in_front = False
            body.append(para(inline(line[3:].strip()), "Heading1"))
        elif line.startswith("### "):
            flush(buf)
            body.append(para(inline(line[4:].strip()), "Heading2"))
        elif in_front and title_done:
            flush(buf)
            body.append(para(inline(s), "Subtitle"))
        elif s.startswith("!["):
            flush(buf)
            m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", s)
            data = (md_path.parent / m.group(2)).read_bytes()
            media.append((f"image{len(media) + 1}.png", data))
            rid = f"rIdImg{len(media)}"
            body.append(para(image_xml(rid, len(media), data, m.group(1)), "Figure"))
        elif s.startswith("*Figure"):
            flush(buf)
            cap = [s]
            while i + 1 < len(lines) and lines[i + 1].strip():
                i += 1
                cap.append(lines[i].strip())
            body.append(para(inline(" ".join(cap).strip("*")), "Caption"))
        elif s.startswith("|"):
            if buf:  # an introductory line stays with its table
                body.append(para(inline(" ".join(x.strip() for x in buf)), "Body",
                                 "<w:keepNext/>"))
                buf.clear()
            elif body and body[-1].startswith("<w:p><w:pPr><w:pStyle w:val=\"Body\"/>"):
                body[-1] = body[-1].replace('<w:pStyle w:val="Body"/>',
                                            '<w:pStyle w:val="Body"/><w:keepNext/>', 1)
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = split_row(lines[i])
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            body.append(table_xml(rows))
            continue
        elif re.match(r"^\s*- ", line):
            flush(buf)
            while i < len(lines) and re.match(r"^\s*- ", lines[i]):
                level = 1 if len(lines[i]) - len(lines[i].lstrip()) >= 2 else 0
                item = [lines[i].strip()[2:]]
                i += 1
                while (i < len(lines) and lines[i].strip() and not re.match(r"^\s*- ", lines[i])
                       and lines[i].startswith("  ")):
                    item.append(lines[i].strip())
                    i += 1
                body.append(para(inline(" ".join(item)), "ListBullet",
                                 f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="1"/>'
                                 "</w:numPr>"))
            continue
        elif re.match(r"^\d+\. ", line):
            flush(buf)
            lists.append(len(lists) + 1)
            num_id = lists[-1]
            while i < len(lines) and re.match(r"^\d+\. ", lines[i]):
                item = [re.sub(r"^\d+\.\s+", "", lines[i].strip())]
                i += 1
                while (i < len(lines) and lines[i].strip() and lines[i].startswith("   ")
                       and not re.match(r"^\d+\. ", lines[i])):
                    item.append(lines[i].strip())
                    i += 1
                body.append(para(inline(" ".join(item)), "ListNumber",
                                 f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/>'
                                 "</w:numPr>"))
            continue
        else:
            buf.append(s)
        i += 1
    flush(buf)

    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter1"/>'
            '<w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" '
            'w:footer="720" w:gutter="0"/></w:sectPr>')
    ns = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
          'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {ns}>'
                f"<w:body>{''.join(body)}{sect}</w:body></w:document>")

    rels = ['<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/styles" Target="styles.xml"/>',
            '<Relationship Id="rIdNumbering" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/numbering" Target="numbering.xml"/>',
            '<Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/footer" Target="footer1.xml"/>',
            '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/settings" Target="settings.xml"/>']
    rels += [f'<Relationship Id="rIdImg{k + 1}" Type="http://schemas.openxmlformats.org/'
             f'officeDocument/2006/relationships/image" Target="media/{name}"/>'
             for k, (name, _) in enumerate(media)]

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("docProps/core.xml", core_xml())
        z.writestr("docProps/app.xml", APP_XML)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/numbering.xml", numbering_xml(lists[1:]))
        z.writestr("word/settings.xml", SETTINGS)
        z.writestr("word/footer1.xml", FOOTER)
        z.writestr("word/_rels/document.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
                   'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(rels) + "</Relationships>")
        for name, data in media:
            z.writestr(f"word/media/{name}", data)


# --- fixed parts --------------------------------------------------------------------------------

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.numbering+xml"/>'
    '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.settings+xml"/>'
    '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.footer+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-'
    'package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.extended-properties+xml"/>'
    "</Types>")

ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/'
    'metadata/core-properties" Target="docProps/core.xml"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/extended-properties" Target="docProps/app.xml"/>'
    "</Relationships>")


def core_xml() -> str:
    """Document properties: title and authors."""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
        'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:title>TriGuard: Stacking Three Cheap Defenses Against Indirect Prompt Injection in "
        "Tool-Using LLM Agents</dc:title>"
        "<dc:creator>Angaddeep Singh Gupta; Samuel Paul Chetty</dc:creator>"
        "</cp:coreProperties>")


APP_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
    "<Application>TriGuard report_to_docx.py</Application></Properties>")

SETTINGS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:defaultTabStop w:val="720"/><w:compat><w:compatSetting w:name="compatibilityMode" '
    'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')

FOOTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
    '<w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:rPr><w:sz w:val="18"/></w:rPr>'
    '<w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:fldChar w:fldCharType="separate"/></w:r>'
    '<w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:t>1</w:t></w:r>'
    '<w:r><w:rPr><w:sz w:val="18"/></w:rPr><w:fldChar w:fldCharType="end"/></w:r>'
    "</w:p></w:ftr>")


def style(sid: str, name: str, ppr: str = "", rpr: str = "", based: str = "Normal",
          extra: str = "") -> str:
    """One paragraph style."""
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>'
            f'<w:basedOn w:val="{based}"/><w:qFormat/>{extra}<w:pPr>{ppr}</w:pPr>'
            f"<w:rPr>{rpr}</w:rPr></w:style>")


STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    f'<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" '
    f'w:eastAsia="{FONT}" w:cs="{FONT}"/><w:sz w:val="22"/><w:szCs w:val="22"/>'
    '<w:lang w:val="en-US"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
    '<w:spacing w:after="0" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "<w:qFormat/></w:style>"
    + style("Body", "Body Text", '<w:spacing w:after="140"/><w:jc w:val="both"/>')
    + style("Title", "Title", '<w:spacing w:before="0" w:after="200"/><w:jc w:val="center"/>'
            '<w:keepNext/>',
            '<w:b/><w:sz w:val="36"/><w:szCs w:val="36"/><w:color w:val="14213D"/>')
    + style("Subtitle", "Subtitle", '<w:spacing w:after="60"/><w:jc w:val="center"/>',
            '<w:sz w:val="22"/><w:color w:val="404040"/>')
    + style("Heading1", "heading 1", '<w:keepNext/><w:keepLines/><w:spacing w:before="320" '
            'w:after="120"/><w:outlineLvl w:val="0"/>',
            '<w:b/><w:sz w:val="30"/><w:szCs w:val="30"/><w:color w:val="14213D"/>')
    + style("Heading2", "heading 2", '<w:keepNext/><w:keepLines/><w:spacing w:before="220" '
            'w:after="100"/><w:outlineLvl w:val="1"/>',
            '<w:b/><w:sz w:val="25"/><w:szCs w:val="25"/><w:color w:val="1F3A60"/>')
    + style("ListBullet", "List Bullet", '<w:spacing w:after="80"/><w:jc w:val="both"/>')
    + style("ListNumber", "List Number", '<w:spacing w:after="80"/><w:jc w:val="both"/>')
    + style("TableText", "Table Text", '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/>')
    + style("AfterTable", "After Table", '<w:spacing w:after="120"/>', '<w:sz w:val="12"/>')
    + style("Figure", "Figure", '<w:keepNext/><w:spacing w:before="120" w:after="60"/>'
            '<w:jc w:val="center"/>')
    + style("Caption", "caption", '<w:spacing w:after="200"/><w:jc w:val="center"/>',
            '<w:i/><w:sz w:val="19"/><w:szCs w:val="19"/><w:color w:val="404040"/>')
    + "</w:styles>")


def numbering_xml(ordered: list[int]) -> str:
    """Bullets (numId 1, two levels) and one restarting decimal list per numbered list."""
    bullet = ('<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>'
              '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/>'
              '<w:lvlText w:val="&#8226;"/><w:lvlJc w:val="left"/>'
              '<w:pPr><w:ind w:left="360" w:hanging="260"/></w:pPr>'
              f'<w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}"/></w:rPr></w:lvl>'
              '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="bullet"/>'
              '<w:lvlText w:val="&#8211;"/><w:lvlJc w:val="left"/>'
              '<w:pPr><w:ind w:left="720" w:hanging="260"/></w:pPr>'
              f'<w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}"/></w:rPr></w:lvl>'
              "</w:abstractNum>")
    decimal = ('<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="singleLevel"/>'
               '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
               '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/>'
               '<w:pPr><w:ind w:left="360" w:hanging="300"/></w:pPr></w:lvl></w:abstractNum>')
    nums = '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    for n in ordered:
        nums += (f'<w:num w:numId="{n}"><w:abstractNumId w:val="1"/>'
                 '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"{bullet}{decimal}{nums}</w:numbering>")


def main(argv=None) -> int:
    """Convert the report."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", nargs="?", type=Path, default=ROOT / "report" / "report.md")
    p.add_argument("-o", "--output", type=Path, default=ROOT / "report" / "report.docx")
    args = p.parse_args(argv)
    convert(args.source, args.output)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
