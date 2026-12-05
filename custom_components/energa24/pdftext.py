"""Minimalny odczyt tekstu z faktur PDF Energa (czcionki CID z ToUnicode, strumienie Flate).

Bez zewnetrznych bibliotek: HA nie ma czytnika PDF. Wystarcza do wyciagniecia okresu
rozliczeniowego i zuzycia kWh; nie jest ogolnym parserem PDF.
"""
from __future__ import annotations

from datetime import date
import re
import zlib

_OBJ = re.compile(rb"(\d+)\s+0\s+obj(.*?)endobj", re.S)
_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)


def _streams(obj_body: bytes) -> list[bytes]:
    out = []
    for raw in _STREAM.findall(obj_body):
        try:
            out.append(zlib.decompress(raw))
        except zlib.error:
            out.append(raw)
    return out


def _parse_cmap(cmap: bytes) -> dict[int, str]:
    table: dict[int, str] = {}
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", cmap, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            table[int(src, 16)] = bytes.fromhex(dst.decode()).decode("utf-16-be", "ignore")
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", cmap, re.S):
        # Forma z tablica: <lo> <hi> [<u1> <u2> ...]
        for lo, _hi, arr in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", block, re.S):
            for i, dst in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", arr)):
                table[int(lo, 16) + i] = bytes.fromhex(dst.decode()).decode("utf-16-be", "ignore")
        # Forma ciagla: <lo> <hi> <start>
        for lo, hi, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            start = int(dst, 16)
            for i, code in enumerate(range(int(lo, 16), int(hi, 16) + 1)):
                table.setdefault(code, chr(start + i))
    return table


def _unescape(lit: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(lit):
        c = lit[i]
        if c == 0x5C and i + 1 < len(lit):  # backslash
            n = lit[i + 1]
            if 0x30 <= n <= 0x37:
                j = i + 1
                while j < len(lit) and j < i + 4 and 0x30 <= lit[j] <= 0x37:
                    j += 1
                out.append(int(lit[i + 1:j], 8) & 0xFF)
                i = j
                continue
            out.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def _strings(content: bytes) -> list[bytes]:
    """Napisy z operatorow Tj/TJ (literal w nawiasach albo hex), w kolejnosci wystapienia; ET = koniec linii."""
    out: list[bytes] = []
    i, n = 0, len(content)
    while i < n:
        c = content[i]
        if c == 0x28:  # (
            depth, j, buf = 1, i + 1, bytearray()
            while j < n and depth:
                ch = content[j]
                if ch == 0x5C:
                    buf += content[j:j + 2]
                    j += 2
                    continue
                if ch == 0x28:
                    depth += 1
                elif ch == 0x29:
                    depth -= 1
                    if not depth:
                        break
                buf.append(ch)
                j += 1
            out.append(_unescape(bytes(buf)))
            i = j + 1
            continue
        if c == 0x3C and i + 1 < n and content[i + 1] != 0x3C:  # <hex>
            j = content.find(b">", i)
            if j > i:
                try:
                    out.append(bytes.fromhex(content[i + 1:j].decode()))
                except ValueError:
                    pass
                i = j + 1
                continue
        if content[i:i + 2] == b"ET":
            out.append(b"\n")
        i += 1
    return out


def pdf_text(data: bytes) -> str:
    objects = {int(num): body for num, body in _OBJ.findall(data)}
    cmap: dict[int, str] = {}
    for body in objects.values():
        for stream in _streams(body):
            if b"beginbfchar" in stream or b"beginbfrange" in stream:
                cmap.update(_parse_cmap(stream))
    parts: list[str] = []
    for body in objects.values():
        if b"/Image" in body.split(b"stream", 1)[0] or b"/FontFile" in body.split(b"stream", 1)[0]:
            continue
        for stream in _streams(body):
            # Tylko strumienie tresci z tekstem (BT ... Tf ... ET), bez obrazow i czcionek.
            if not (re.search(rb"\bBT\b", stream) and b"Tf" in stream and re.search(rb"\bET\b", stream)):
                continue
            for raw in _strings(stream):
                if raw == b"\n":
                    parts.append("\n")
                    continue
                if cmap and len(raw) % 2 == 0:
                    parts.append("".join(cmap.get(int.from_bytes(raw[k:k + 2], "big"), "") for k in range(0, len(raw), 2)))
                else:
                    parts.append(raw.decode("latin-1", "ignore"))
    return "".join(parts)


_PERIOD = re.compile(r"Rozliczenie za okres\s*(\d{2})\.(\d{2})\.(\d{4})\s*-\s*(\d{2})\.(\d{2})\.(\d{4})")
_KWH = re.compile(r"Zu[żz]ycie energii elektrycznej:\s*([\d\s ]+)\s*kWh")


def billing_info(data: bytes) -> dict | None:
    """{"od": date, "do": date, "kwh": float} z faktury Energa albo None."""
    text = pdf_text(data)
    period = _PERIOD.search(text)
    kwh = _KWH.search(text)
    if not period or not kwh:
        return None
    d1, m1, y1, d2, m2, y2 = (int(x) for x in period.groups())
    value = float(re.sub(r"\s", "", kwh.group(1)) or 0)
    return {"od": date(y1, m1, d1), "do": date(y2, m2, d2), "kwh": value}
