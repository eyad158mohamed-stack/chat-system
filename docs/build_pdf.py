"""
docs/build_pdf.py
Owner: Student 4

Turns docs/design.md into docs/design.pdf with the required format:
11 pt font, single-spaced, normal margins, headings + bullets.

Run from the project folder:
    python -m pip install markdown
    python docs/build_pdf.py

Needs Microsoft Edge or Google Chrome (used to print the page to PDF).
"""
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

DOCS = Path(__file__).resolve().parent
SOURCE = DOCS / "design.md"
HTML = DOCS / "design.html"
PDF = DOCS / "design.pdf"

CSS = """
@page { size: A4; margin: 2.54cm; }
body { font-family: Calibri, Arial, sans-serif; font-size: 11pt; line-height: 1.15; margin: 0; }
h1 { font-size: 14pt; margin: 0 0 2pt; }
h2 { font-size: 12pt; margin: 8pt 0 2pt; border-bottom: 1px solid #999; }
h3 { font-size: 11pt; margin: 5pt 0 1pt; }
p { margin: 0 0 3pt; }
ul { margin: 0 0 3pt; padding-left: 16pt; }
li { margin: 0; }
table { border-collapse: collapse; margin: 2pt 0 4pt; font-size: 11pt; }
th, td { border: 1px solid #999; padding: 1pt 5pt; text-align: left; }
th { background: #eee; }
code { font-family: Consolas, monospace; font-size: 10.5pt; }
img.fig { display: block; width: 100%; max-height: 5.2cm; margin: 3pt auto; }
.charts { display: flex; gap: 6pt; }
.charts img { width: 50%; }
"""

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    shutil.which("msedge") or "",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]


def main():
    body = markdown.markdown(SOURCE.read_text(encoding="utf-8"), extensions=["tables"])
    HTML.write_text(
        f'<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head>'
        f"<body>{body}</body></html>",
        encoding="utf-8",
    )
    browser = next((b for b in BROWSERS if b and Path(b).exists()), None)
    if browser is None:
        sys.exit("Edge or Chrome not found: open docs/design.html and print it to PDF by hand.")
    subprocess.run(
        [browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={PDF}", HTML.as_uri()],
        check=True, capture_output=True,
    )
    HTML.unlink()
    print("Wrote", PDF)


if __name__ == "__main__":
    main()
