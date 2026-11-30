"""Build the short APA-style report as Word (.docx) and PDF from report/apa/report_apa.md.

    .venv/bin/python scripts/apa_report.py [report/apa/report_apa.md] [--out-dir report/apa]

APA 7 student-paper layout, single-spaced as the course requires: Times New Roman 12 pt, 1-inch
margins, page number top right, a title page, the title repeated on page 2, centred bold level-1
headings, flush-left bold level-2 headings, 0.5-inch first-line indents, APA tables (number in
bold, title in italics, horizontal rules only), figures, and a references page with hanging
indents. The PDF is printed by Chrome from an HTML rendering of the same source.

Source conventions: "% key: value" lines give the title page; "# " and "## " are headings;
"- " starts a bullet; "TABLE n | title" is followed by a Markdown table; "FIGURE n | title | path";
"NOTE: text" follows a table or figure; **bold** and *italic* inline; "# References" starts the
reference list.
"""

from __future__ import annotations

import argparse
import html
import re
import struct
import subprocess
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FONT = "Times New Roman"
TEXT_WIDTH_IN = 6.5
EMU = 914400

# --------------------------------------------------------------------------------------------
# Parsing


def parse(src: Path) -> tuple[dict, list[tuple]]:
    """Return the title-page fields and a list of blocks (kind, ...)."""
    meta: dict[str, str] = {}
    blocks: list[tuple] = []
    lines = src.read_text(encoding="utf-8").splitlines()
    i = 0
    in_refs = False
    while i < len(lines):
        line = lines[i].rstrip()
        if line.startswith("% "):
            key, _, value = line[2:].partition(":")
            meta[key.strip()] = value.strip()
        elif not line:
            pass
        elif line.startswith("## "):
            blocks.append(("h2", line[3:]))
        elif line.startswith("# "):
            in_refs = line[2:].strip() == "References"
            blocks.append(("refs_head",) if in_refs else ("h1", line[2:]))
        elif line.startswith("- "):
            blocks.append(("bullet", line[2:]))
        elif line.startswith("TABLE "):
            num, title = [p.strip() for p in line[6:].split("|", 1)]
            rows = []
            i += 1
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append(cells)
                i += 1
            blocks.append(("table", num, title, rows))
            continue
        elif line.startswith("FIGURE "):
            num, title, path = [p.strip() for p in line[7:].split("|", 2)]
            blocks.append(("figure", num, title, (src.parent / path).resolve()))
        elif line.startswith("NOTE: "):
            blocks.append(("note", line[6:]))
        else:
            blocks.append(("ref" if in_refs else "p", line))
        i += 1
    return meta, blocks


_INLINE = re.compile(r"\*\*(.+?)\*\*|\*(.+?)\*")


def spans(text: str, bold=False, italic=False) -> list[tuple[str, bool, bool]]:
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], bold, italic))
        if m.group(1) is not None:
            out += spans(m.group(1), True, italic)
        else:
            out += spans(m.group(2), bold, True)
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], bold, italic))
    return out


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    w, h = struct.unpack(">II", data[16:24])
    return w, h


# --------------------------------------------------------------------------------------------
# Word


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def wrun(text: str, bold=False, italic=False, size=None) -> str:
    rpr = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
    if size:
        rpr += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    rpr = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{esc(text)}</w:t></w:r>'


def wruns(text: str, bold=False, italic=False, size=None) -> str:
    return "".join(wrun(t, b, i, size) for t, b, i in spans(text, bold, italic))


def wpara(runs: str, style: str = "Body", extra: str = "") -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{extra}</w:pPr>{runs}</w:p>'


def wtable(rows: list[list[str]]) -> str:
    ncol = len(rows[0])
    first = 2.6 if ncol == 3 else TEXT_WIDTH_IN / ncol
    widths = [first] + [(TEXT_WIDTH_IN - first) / (ncol - 1)] * (ncol - 1)
    dxa = [int(w * 1440) for w in widths]
    grid = "".join(f'<w:gridCol w:w="{d}"/>' for d in dxa)
    line = '<w:{0} w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
    out = [
        "<w:tbl><w:tblPr>"
        f'<w:tblW w:w="{sum(dxa)}" w:type="dxa"/>'
        f"<w:tblBorders>{line.format('top')}{line.format('bottom')}</w:tblBorders>"
        '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/>'
        '<w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar>'
        f"</w:tblPr><w:tblGrid>{grid}</w:tblGrid>"
    ]
    for r, row in enumerate(rows):
        cells = []
        for c, (text, d) in enumerate(zip(row, dxa, strict=True)):
            borders = f"<w:tcBorders>{line.format('bottom')}</w:tcBorders>" if r == 0 else ""
            align = "" if c == 0 else '<w:jc w:val="center"/>'
            cells.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{d}" w:type="dxa"/>{borders}</w:tcPr>'
                f'<w:p><w:pPr><w:pStyle w:val="TableText"/>{align}</w:pPr>'
                f"{wruns(text, bold=False)}</w:p></w:tc>"
            )
        head = ("<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>" if r == 0
                else "<w:trPr><w:cantSplit/></w:trPr>")
        out.append(f"<w:tr>{head}{''.join(cells)}</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def wimage(rid: str, idx: int, path: Path) -> str:
    w, h = png_size(path)
    cx = int(TEXT_WIDTH_IN * EMU)
    cy = int(cx * h / w)
    return (
        '<w:p><w:pPr><w:pStyle w:val="FigureImage"/></w:pPr><w:r><w:drawing>'
        f'<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:docPr id="{idx}" name="Figure {idx}" descr="Figure {idx}"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{idx}" name="figure{idx}.png"/><pic:cNvPicPr/>'
        f'</pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch>'
        '</pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/>'
        f'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )


def title_page_docx(meta: dict) -> str:
    out = [wpara("", "TitleCenter") for _ in range(4)]
    out.append(wpara(wrun(meta["title"], bold=True), "TitleCenter"))
    out.append(wpara("", "TitleCenter"))
    for key in ("authors", "affiliation", "course", "instructor", "date"):
        out.append(wpara(wruns(meta[key]), "TitleCenter"))
    return "".join(out)


def build_docx(meta: dict, blocks: list[tuple], out: Path) -> None:
    body = [title_page_docx(meta),
            wpara(wrun(meta["title"], bold=True), "TitleCenter", "<w:pageBreakBefore/>")]
    media: list[Path] = []
    for b in blocks:
        kind = b[0]
        if kind == "p":
            body.append(wpara(wruns(b[1])))
        elif kind == "h1":
            body.append(wpara(wruns(b[1]), "Heading1"))
        elif kind == "h2":
            body.append(wpara(wruns(b[1]), "Heading2"))
        elif kind == "bullet":
            body.append(wpara(wruns(b[1]), "Bullet",
                              '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'))
        elif kind == "table":
            body.append(wpara(wrun(f"Table {b[1]}", bold=True), "CaptionLabel"))
            body.append(wpara(wrun(b[2], italic=True), "CaptionTitle"))
            body.append(wtable(b[3]))
        elif kind == "figure":
            media.append(b[3])
            body.append(wpara(wrun(f"Figure {b[1]}", bold=True), "CaptionLabel"))
            body.append(wpara(wrun(b[2], italic=True), "CaptionTitle"))
            body.append(wimage(f"rIdImg{len(media)}", len(media), b[3]))
        elif kind == "note":
            body.append(wpara(wrun("Note. ", italic=True) + wruns(b[1]), "Note"))
        elif kind == "refs_head":
            body.append(wpara(wrun("References", bold=True), "Heading1",
                              '<w:pageBreakBefore/>'))
        elif kind == "ref":
            body.append(wpara(wruns(b[1]), "Reference"))
    sect = (
        '<w:sectPr><w:headerReference w:type="default" r:id="rIdHeader"/>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" '
        'w:footer="720" w:gutter="0"/></w:sectPr>'
    )
    ns = (
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
    )
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {ns}>'
                f"<w:body>{''.join(body)}{sect}</w:body></w:document>")
    rels = [
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/styles" Target="styles.xml"/>',
        '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/settings" Target="settings.xml"/>',
        '<Relationship Id="rIdNumbering" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/numbering" Target="numbering.xml"/>',
        '<Relationship Id="rIdHeader" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/header" Target="header1.xml"/>',
    ]
    for n, _ in enumerate(media, 1):
        rels.append(f'<Relationship Id="rIdImg{n}" Type="http://schemas.openxmlformats.org/'
                    f'officeDocument/2006/relationships/image" Target="media/image{n}.png"/>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns='
                '"http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(rels) + "</Relationships>")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp='
        '"http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc='
        '"http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi='
        f'"http://www.w3.org/2001/XMLSchema-instance"><dc:title>{esc(meta["title"])}</dc:title>'
        f"<dc:creator>{esc(meta['authors'])}</dc:creator>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
        "</cp:coreProperties>"
    )
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", APP)
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/settings.xml", SETTINGS)
        z.writestr("word/numbering.xml", NUMBERING)
        z.writestr("word/header1.xml", HEADER)
        for n, path in enumerate(media, 1):
            z.write(path, f"word/media/image{n}.png")


CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.'
    'openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType='
    '"application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" '
    'ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.settings+xml"/><Override PartName="/word/numbering.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
    '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.header+xml"/><Override PartName="/docProps/core.xml" '
    'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override '
    'PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.'
    'extended-properties+xml"/></Types>'
)
ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.'
    'openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
    'openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/'
    'document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
    'relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-'
    'properties" Target="docProps/app.xml"/></Relationships>'
)
APP = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.'
    'openxmlformats.org/officeDocument/2006/extended-properties"><Application>TriGuard '
    "apa_report.py</Application></Properties>"
)
SETTINGS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings xmlns:w="http://schemas.'
    'openxmlformats.org/wordprocessingml/2006/main"><w:defaultTabStop w:val="720"/>'
    '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/'
    'office/word" w:val="15"/></w:compat></w:settings>'
)
HEADER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr xmlns:w="http://schemas.'
    'openxmlformats.org/wordprocessingml/2006/main"><w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
    '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:hdr>'
)
NUMBERING = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering xmlns:w="http://schemas.'
    'openxmlformats.org/wordprocessingml/2006/main"><w:abstractNum w:abstractNumId="0">'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/>'
    '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="1080" w:hanging="360"/></w:pPr>'
    '<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/></w:rPr></w:lvl>'
    '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
)


def _style(sid: str, ppr: str = "", rpr: str = "", based: str = "Normal") -> str:
    return (f'<w:style w:type="paragraph" w:customStyle="1" w:styleId="{sid}">'
            f'<w:name w:val="{sid}"/>'
            f'<w:basedOn w:val="{based}"/><w:qFormat/><w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr>'
            "</w:style>")


STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.'
    'openxmlformats.org/wordprocessingml/2006/main"><w:docDefaults><w:rPrDefault><w:rPr>'
    f'<w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:cs="{FONT}" w:eastAsia="{FONT}"/>'
    '<w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'
    "</w:pPr></w:pPrDefault></w:docDefaults>"
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "<w:qFormat/></w:style>"
    + _style("Body", '<w:spacing w:after="120"/><w:ind w:firstLine="720"/>')
    + _style("TitleCenter", '<w:jc w:val="center"/>')
    + '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
    '<w:basedOn w:val="Normal"/><w:next w:val="Body"/><w:qFormat/><w:pPr><w:keepNext/>'
    '<w:spacing w:before="240" w:after="120"/><w:jc w:val="center"/><w:outlineLvl w:val="0"/>'
    '</w:pPr><w:rPr><w:b/><w:bCs/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
    '<w:basedOn w:val="Normal"/><w:next w:val="Body"/><w:qFormat/><w:pPr><w:keepNext/>'
    '<w:spacing w:before="160" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/>'
    "<w:bCs/></w:rPr></w:style>"
    + _style("Bullet", '<w:spacing w:after="60"/>')
    + _style("CaptionLabel", '<w:keepNext/><w:spacing w:before="120"/>')
    + _style("CaptionTitle", '<w:keepNext/><w:spacing w:after="80"/>')
    + _style("FigureImage", '<w:keepNext/><w:jc w:val="center"/>')
    + _style("TableText", "", '<w:sz w:val="22"/><w:szCs w:val="22"/>')
    + _style("Note", '<w:spacing w:before="60" w:after="160"/>',
             '<w:sz w:val="22"/><w:szCs w:val="22"/>')
    + _style("Reference", '<w:spacing w:after="120"/><w:ind w:left="720" w:hanging="720"/>')
    + "</w:styles>"
)

# --------------------------------------------------------------------------------------------
# HTML / PDF

CSS = """
@page { size: Letter; margin: 1in;
  @top-right { content: counter(page); font: 12pt 'Times New Roman', Times, serif; } }
html { font: 12pt/1.15 'Times New Roman', Times, serif; color: #000; }
body { margin: 0; }
p { margin: 0 0 6pt; text-indent: 0.5in; text-align: left; }
.title-page { page-break-after: always; text-align: center; padding-top: 1.6in; }
.title-page p { text-indent: 0; text-align: center; margin: 0; }
.title-page .t { font-weight: bold; margin-bottom: 12pt; }
.title { text-indent: 0; text-align: center; font-weight: bold; margin: 0 0 6pt; }
h1 { font-size: 12pt; font-weight: bold; text-align: center; margin: 12pt 0 6pt;
  break-after: avoid; }
h2 { font-size: 12pt; font-weight: bold; text-align: left; margin: 8pt 0 4pt; break-after: avoid; }
ul { margin: 0 0 6pt 0.5in; padding-left: 0.25in; }
li { margin: 0 0 3pt; }
.cap-label { text-indent: 0; font-weight: bold; margin: 6pt 0 0; break-after: avoid; }
.cap-title { text-indent: 0; font-style: italic; margin: 0 0 4pt; break-after: avoid; }
table { border-collapse: collapse; width: 100%; font-size: 11pt; border-top: 1px solid #000;
  border-bottom: 1px solid #000; break-inside: avoid; }
th { font-weight: normal; border-bottom: 1px solid #000; padding: 2pt 4pt; }
td { padding: 2pt 4pt; }
th:not(:first-child), td:not(:first-child) { text-align: center; }
th:first-child, td:first-child { text-align: left; }
img { display: block; width: 100%; margin: 2pt 0; break-inside: avoid; }
.note { text-indent: 0; font-size: 11pt; margin: 3pt 0 8pt; }
.refs-head { break-before: page; }
.ref { text-indent: -0.5in; padding-left: 0.5in; margin: 0 0 6pt; overflow-wrap: anywhere; }
"""


def hspans(text: str) -> str:
    out = []
    for t, b, i in spans(text):
        t = html.escape(t)
        if i:
            t = f"<i>{t}</i>"
        if b:
            t = f"<b>{t}</b>"
        out.append(t)
    return "".join(out)


def build_html(meta: dict, blocks: list[tuple]) -> str:
    out = ['<div class="title-page">', f'<p class="t">{html.escape(meta["title"])}</p>']
    for key in ("authors", "affiliation", "course", "instructor", "date"):
        out.append(f"<p>{hspans(meta[key])}</p>")
    out.append("</div>")
    out.append(f'<p class="title">{html.escape(meta["title"])}</p>')
    in_list = False
    for b in blocks:
        if b[0] != "bullet" and in_list:
            out.append("</ul>")
            in_list = False
        kind = b[0]
        if kind == "p":
            out.append(f"<p>{hspans(b[1])}</p>")
        elif kind == "h1":
            out.append(f"<h1>{hspans(b[1])}</h1>")
        elif kind == "h2":
            out.append(f"<h2>{hspans(b[1])}</h2>")
        elif kind == "bullet":
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{hspans(b[1])}</li>")
        elif kind == "table":
            out.append(f'<p class="cap-label">Table {b[1]}</p>')
            out.append(f'<p class="cap-title">{html.escape(b[2])}</p><table>')
            for r, row in enumerate(b[3]):
                tag = "th" if r == 0 else "td"
                out.append("<tr>" + "".join(f"<{tag}>{hspans(c)}</{tag}>" for c in row) + "</tr>")
            out.append("</table>")
        elif kind == "figure":
            out.append(f'<p class="cap-label">Figure {b[1]}</p>')
            out.append(f'<p class="cap-title">{html.escape(b[2])}</p>')
            out.append(f'<img src="{b[3].as_uri()}" alt="Figure {b[1]}">')
        elif kind == "note":
            out.append(f'<p class="note"><i>Note.</i> {hspans(b[1])}</p>')
        elif kind == "refs_head":
            out.append('<h1 class="refs-head">References</h1>')
        elif kind == "ref":
            out.append(f'<p class="ref">{hspans(b[1])}</p>')
    if in_list:
        out.append("</ul>")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>'
            f'{html.escape(meta["title"])}</title><style>{CSS}</style></head><body>'
            + "\n".join(out) + "</body></html>")


def build_pdf(page: str, out: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "report.html"
        src.write_text(page, encoding="utf-8")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={out}", src.as_uri()],
                       check=True, capture_output=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", nargs="?", type=Path, default=ROOT / "report/apa/report_apa.md")
    p.add_argument("--out-dir", type=Path, default=ROOT / "report/apa")
    p.add_argument("--name", default="TriGuard_report_APA")
    args = p.parse_args(argv)
    meta, blocks = parse(args.source)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    docx = args.out_dir / f"{args.name}.docx"
    pdf = args.out_dir / f"{args.name}.pdf"
    build_docx(meta, blocks, docx)
    build_pdf(build_html(meta, blocks), pdf)
    print(docx)
    print(pdf)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
