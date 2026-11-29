#!/usr/bin/env python3
"""Text out of an attachment (docx, xlsx, pdf), run inside bin/sandbox.sh: the file is untrusted, so no network and no
reach into the home folder. Standard library for Office files; pdftotext for PDFs. Usage: extract_text.py <in> <out.txt>
"""
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CAP = 200_000


def docx(path):
    """Paragraph text, with tracked insertions marked [+...] and deletions [-...] so a redline reads as one."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    out = []
    for p in root.iter(W + "p"):
        parts = []
        for el in p.iter():
            if el.tag == W + "t":
                parts.append(el.text or "")
            elif el.tag == W + "delText":
                parts.append(f"[-{el.text or ''}-]")
            elif el.tag == W + "tab":
                parts.append("\t")
        text = "".join(parts)
        text = re.sub(r"\[-([^\]]*)-\]\[-", r"[-\1", text)
        if text.strip():
            out.append(text)
    return "\n".join(out)


def xlsx(path):
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(S + "si"):
                shared.append("".join(t.text or "" for t in si.iter(S + "t")))
        out = []
        for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
            out.append(f"## {name.rsplit('/', 1)[-1]}")
            for row in ET.fromstring(z.read(name)).iter(S + "row"):
                cells = []
                for c in row.iter(S + "c"):
                    v = c.find(S + "v")
                    val = (v.text if v is not None else "") or ""
                    cells.append(shared[int(val)] if c.get("t") == "s" and val.isdigit() and int(val) < len(shared) else val)
                if any(cells):
                    out.append("\t".join(cells))
    return "\n".join(out)


def pdf(path):
    r = subprocess.run(["/opt/homebrew/bin/pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, timeout=60)
    return r.stdout


def main(src, dst):
    ext = Path(src).suffix.lower()
    text = {".docx": docx, ".xlsx": xlsx, ".pdf": pdf}.get(ext, lambda p: "")(src)
    Path(dst).write_text(text[:CAP] + ("\n\n(cut at the size cap)" if len(text) > CAP else ""))
    print(len(text))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
