"""Extract slide text from legacy binary PowerPoint (.ppt, OLE2) files (read-only).

Run: uv run --no-project --managed-python --with olefile python prototype/ppt_text.py <file.ppt> [out.txt]

Walks the PowerPoint Document stream record-by-record and decodes TextCharsAtom (UTF-16LE),
TextBytesAtom (cp1252) and CString records; each text atom is one shape's text.
"""
from __future__ import annotations

import struct
import sys

import olefile

TEXT_CHARS = 0x0FA0
TEXT_BYTES = 0x0FA8
CSTRING = 0x0FBA
SLIDE_PERSIST = 0x03F3


def extract(path: str) -> list[tuple[int, int, str]]:
    ole = olefile.OleFileIO(path)
    data = ole.openstream("PowerPoint Document").read()
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(data)
    while i + 8 <= n:
        _vi, rtype, rlen = struct.unpack_from("<HHI", data, i)
        if rlen > n - i - 8:
            break
        body = data[i + 8:i + 8 + rlen]
        if rtype == TEXT_CHARS:
            out.append((i, rtype, body.decode("utf-16le", "replace")))
        elif rtype == TEXT_BYTES:
            out.append((i, rtype, body.decode("cp1252", "replace")))
        elif rtype == CSTRING:
            out.append((i, rtype, body.decode("cp1252", "replace").rstrip("\x00")))
        i += 8 + rlen
    return out


def clean(s: str) -> str:
    return (s.replace("\r", "\n").replace("\x0b", "\n")
            .replace("\x0c", "\n").replace("\x00", ""))


def main() -> int:
    path = sys.argv[1]
    items = extract(path)
    blocks = []
    for k, (off, rtype, s) in enumerate(items, 1):
        s = clean(s).strip()
        if s:
            blocks.append("[%03d @0x%06x type=0x%04x]\n%s\n" % (k, off, rtype, s))
    text = "\n".join(blocks)
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            f.write(text)
        print("wrote", sys.argv[2], "atoms=%d nonempty=%d chars=%d" % (len(items), len(blocks), len(text)))
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
