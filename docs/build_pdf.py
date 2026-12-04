"""Rebuild docs/Project_Deep_Dive.pdf and docs/Validation_Memo.pdf from their .md sources.   Usage: python docs/build_pdf.py"""
import subprocess
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
CSS = """
img { max-width: 100%; border: 1px solid #ddd; border-radius: 6px; margin: 6px 0; }
@page { size: A4; margin: 16mm 15mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10.5pt; line-height: 1.45; color: #1a1a1a; }
h1 { font-size: 21pt; margin: 0 0 4pt; }
h2 { font-size: 14.5pt; margin-top: 20pt; padding-bottom: 3pt; border-bottom: 1.5px solid #1f4e79; color: #1f4e79; break-after: avoid; }
h3 { font-size: 11.5pt; margin-top: 13pt; break-after: avoid; }
table { border-collapse: collapse; width: 100%; margin: 7pt 0 10pt; font-size: 9.5pt; break-inside: avoid; }
th, td { border: 1px solid #c9c9c9; padding: 4pt 6pt; text-align: left; vertical-align: top; }
th { background: #eef3f8; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #f3f3f3; padding: 0 2pt; }
blockquote { margin: 8pt 0; padding: 6pt 10pt; background: #fff8e1; border-left: 4px solid #e0a800; }
blockquote p { margin: 0; }
hr { border: 0; border-top: 1px solid #ddd; margin: 12pt 0; }
p, li { orphans: 3; widows: 3; }
.flow { display: flex; align-items: stretch; gap: 6pt; margin: 6pt 0; break-inside: avoid; }
.box { flex: 1; border: 1.3px solid #1f4e79; border-radius: 5pt; padding: 6pt 8pt; font-size: 9.3pt; background: #eef3f8; }
.box.done { background: #e6f4ea; border-color: #2e7d32; }
.box.todo { background: #f6f6f6; border-color: #999; border-style: dashed; }
.flow + .flow { break-before: avoid; }
.arrow { align-self: center; font-size: 15pt; color: #555; }
"""
for src, name, title in (("deep_dive.md", "Project_Deep_Dive.pdf", "Project Deep Dive"),
                         ("validation_memo.md", "Validation_Memo.pdf", "Validation Memo")):
    html = markdown.markdown((HERE / src).read_text(encoding="utf-8"), extensions=["tables", "md_in_html"])
    page = HERE / "_page.html"
    page.write_text(f"<!doctype html><meta charset='utf-8'><title>{title}</title><style>{CSS}</style>{html}", encoding="utf-8")
    out = HERE / name
    subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out}", page.as_uri()], check=True, capture_output=True)
    page.unlink()
    print(out)
