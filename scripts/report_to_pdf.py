"""Convert report/report.md into a PDF (report/report.pdf) with the installed Google Chrome.

    .venv/bin/python scripts/report_to_pdf.py [report/report.md] [-o report/report.pdf]

Writes a print-styled HTML page (US Letter, 1-inch margins, page numbers, tables and figures kept
whole where possible) into a temporary folder and has Chrome print it headless, with a throwaway
profile and no network use. Handles the same Markdown as scripts/report_to_docx.py; HTML comments
(the report's source notes) are left out.
"""

from __future__ import annotations

import argparse
import html
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

_INLINE = re.compile(r"(\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)"
                     r"|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*]))")

CSS = """
@page { size: Letter; margin: 1in 1in 0.9in 1in;
  @bottom-center { content: counter(page); font: 9pt Calibri, Carlito, Arial, sans-serif;
    color: #555; } }
body { font: 11pt/1.38 Calibri, Carlito, "Helvetica Neue", Arial, sans-serif; color: #1a1a1a; }
h1 { font-size: 18pt; color: #14213D; text-align: center; margin: 0 0 10pt; line-height: 1.2; }
.sub { text-align: center; color: #404040; margin: 0 0 3pt; }
h2 { font-size: 15pt; color: #14213D; margin: 18pt 0 6pt; break-after: avoid; }
h3 { font-size: 12.5pt; color: #1F3A60; margin: 12pt 0 5pt; break-after: avoid; }
p { margin: 0 0 7pt; text-align: justify; }
ul, ol { margin: 0 0 7pt; padding-left: 20pt; }
li { margin: 0 0 4pt; text-align: justify; }
li > ul { margin-top: 4pt; }
code { font-family: Consolas, Menlo, monospace; font-size: 9.5pt; }
pre { background: #F4F2EC; border: 0.5pt solid #D9D4C7; border-radius: 4pt; padding: 6pt 8pt;
  margin: 4pt 0 8pt; white-space: pre-wrap; break-inside: avoid; break-after: avoid; }
li > p { margin: 3pt 0; }
table { width: 100%; border-collapse: collapse; margin: 4pt 0 9pt; font-size: 9pt;
  line-height: 1.25; }
table.keep { break-inside: avoid; }
p:has(+ table), p:has(+ figure), h2:has(+ table), h3:has(+ table) { break-after: avoid; }
th, td { border: 0.5pt solid #BFBFBF; padding: 2.5pt 4pt; text-align: left; vertical-align: top; }
th { background: #E7EEF7; }
tr { break-inside: avoid; }
thead { display: table-header-group; }
figure { margin: 8pt 0 4pt; text-align: center; break-inside: avoid; }
figure img { max-width: 100%; max-height: 7.5in; }
.caption { text-align: center; font-style: italic; font-size: 9.5pt; color: #404040;
  margin: 0 0 10pt; }
"""


def inline(text: str) -> str:
    """HTML for a line of Markdown with **bold**, *italic*, `code` and [links](url)."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        if m.group(2) is not None:
            out.append(f"<b>{inline(m.group(2))}</b>")
        elif m.group(3) is not None:
            out.append(f"<code>{html.escape(m.group(3))}</code>")
        elif m.group(4) is not None:
            out.append(f'<a href="{html.escape(m.group(5))}">{inline(m.group(4))}</a>')
        else:
            out.append(f"<i>{inline(m.group(6))}</i>")
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def render(lines: list[str], md_path: Path, top: bool = False) -> list[str]:
    """HTML for a block of Markdown lines (the whole document when `top`)."""
    out, buf, i, title_done, in_front = [], [], 0, not top, top

    def flush():
        if buf:
            out.append(f"<p>{inline(' '.join(s.strip() for s in buf))}</p>")
            buf.clear()

    while i < len(lines):
        line, s = lines[i], lines[i].strip()
        if not s:
            flush()
        elif s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            indent = min((len(c) - len(c.lstrip()) for c in code if c.strip()), default=0)
            out.append("<pre><code>" + html.escape("\n".join(c[indent:] for c in code))
                       + "</code></pre>")
        elif top and line.startswith("# ") and not title_done:
            flush()
            out.append(f"<h1>{inline(line[2:].strip())}</h1>")
            title_done = True
        elif line.startswith("## "):
            flush()
            in_front = False
            out.append(f"<h2>{inline(line[3:].strip())}</h2>")
        elif line.startswith("### "):
            flush()
            out.append(f"<h3>{inline(line[4:].strip())}</h3>")
        elif top and in_front and title_done:
            flush()
            out.append(f'<p class="sub">{inline(s)}</p>')
        elif s.startswith("!["):
            flush()
            m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", s)
            src = (md_path.parent / m.group(2)).resolve().as_uri()
            out.append(f'<figure><img src="{src}" alt="{html.escape(m.group(1))}"></figure>')
        elif s.startswith("*Figure"):
            flush()
            cap = [s]
            while i + 1 < len(lines) and lines[i + 1].strip():
                i += 1
                cap.append(lines[i].strip())
            out.append(f'<p class="caption">{inline(" ".join(cap).strip("*"))}</p>')
        elif s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            has_header = any(c.strip() for c in rows[0])
            head = ("<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in rows[0])
                    + "</tr></thead>") if has_header else ""
            body = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
                           for r in rows[1:])
            keep = ' class="keep"' if len(rows) <= 16 else ""
            out.append(f"<table{keep}>{head}<tbody>{body}</tbody></table>")
            continue
        elif re.match(r"^\s*- ", line):
            flush()
            items = []  # (level, text)
            while i < len(lines) and re.match(r"^\s*- ", lines[i]):
                level = 1 if len(lines[i]) - len(lines[i].lstrip()) >= 2 else 0
                item = [lines[i].strip()[2:]]
                i += 1
                while (i < len(lines) and lines[i].strip() and not re.match(r"^\s*- ", lines[i])
                       and lines[i].startswith("  ")):
                    item.append(lines[i].strip())
                    i += 1
                items.append((level, inline(" ".join(item))))
            parts, open_sub = ["<ul>"], False
            for level, text in items:
                if level == 1 and not open_sub:
                    parts[-1] = parts[-1].removesuffix("</li>")
                    parts.append("<ul>")
                    open_sub = True
                elif level == 0 and open_sub:
                    parts.append("</ul></li>")
                    open_sub = False
                parts.append(f"<li>{text}</li>")
            if open_sub:
                parts.append("</ul></li>")
            parts.append("</ul>")
            out.append("".join(parts))
            continue
        elif re.match(r"^\d+\. ", line):
            flush()
            first = int(re.match(r"^(\d+)", line).group(1))
            items = []
            while i < len(lines) and re.match(r"^\d+\. ", lines[i]):
                block = [re.sub(r"^\d+\.\s+", "", lines[i])]
                i += 1
                # the item runs on while lines are blank or indented (text, sub-lists, code)
                while i < len(lines) and (not lines[i].strip() or lines[i].startswith("   ")):
                    if not lines[i].strip() and not (i + 1 < len(lines)
                                                     and lines[i + 1].startswith("   ")):
                        break
                    block.append(lines[i][3:] if lines[i].startswith("   ") else "")
                    i += 1
                body = "".join(render(block, md_path))
                if body.count("<p>") == 1 and body.startswith("<p>"):
                    body = body[3:].replace("</p>", "", 1)
                items.append(f"<li>{body}</li>")
                while i < len(lines) and not lines[i].strip():
                    if i + 1 < len(lines) and re.match(r"^\d+\. ", lines[i + 1]):
                        i += 1
                    else:
                        break
            start = f' start="{first}"' if first != 1 else ""
            out.append(f"<ol{start}>{''.join(items)}</ol>")
            continue
        else:
            buf.append(s)
        i += 1
    flush()
    return out


def to_html(md_path: Path) -> str:
    """The document as one HTML page."""
    lines = re.sub(r"<!--.*?-->", "", md_path.read_text(), flags=re.S).splitlines()
    body = "".join(render(lines, md_path, top=True))
    title = html.escape(next((x[2:].strip() for x in lines if x.startswith("# ")), "Document"))
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{CSS}</style></head><body>{body}</body></html>")


def main(argv=None) -> int:
    """Write the HTML and print it to PDF with Chrome."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", nargs="?", type=Path, default=ROOT / "report" / "report.md")
    p.add_argument("-o", "--output", type=Path, default=ROOT / "report" / "report.pdf")
    args = p.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "report.html"
        page.write_text(to_html(args.source.resolve()))
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--disable-extensions",
                        "--no-first-run", "--no-default-browser-check", "--no-pdf-header-footer",
                        f"--user-data-dir={Path(tmp) / 'profile'}",
                        f"--print-to-pdf={args.output.resolve()}", page.as_uri()],
                       check=True, capture_output=True, timeout=120)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
