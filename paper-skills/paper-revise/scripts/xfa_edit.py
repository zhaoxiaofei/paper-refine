#!/usr/bin/env python3
"""Read or edit a fillable dynamic XFA form's ``datasets`` packet.

This helper is deliberately narrow: a PDF is accepted only when its AcroForm
carries an XFA packet array with a live ``datasets`` stream.  It edits only
answer leaves in that XML packet and never rewrites the rendered pages.  A
plain/AcroForm-only PDF, a PDF whose XFA is one monolithic XDP stream, and any
figure or uncompressed-page PDF are rejected.

Usage::

    python3 xfa_edit.py list form.pdf --nonempty
    python3 xfa_edit.py get form.pdf Maincontent/Life/limitations
    python3 xfa_edit.py set in.pdf out.pdf --set Key=Value
    python3 xfa_edit.py set in.pdf out.pdf --edits edits.json
    python3 xfa_edit.py diff before.pdf after.pdf

The writer appends a standards-compliant incremental PDF update: the original
bytes and all non-dataset XFA packets stay untouched, and the replacement
datasets stream overrides the old object.  The result is verified by reopening
it.  Editing changes the document bytes, so an existing digital signature or
Reader Extensions signature no longer verifies; the helper leaves that signature
dictionary in place.  Inputs are opened as regular files (no symlinks, FIFOs or
over-size files) under the read budget.  Visual rendering still requires an
XFA-capable viewer (Adobe Acrobat Reader/Pro); browser, Poppler and office PDF
viewers show the fallback page.
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import errno
import json
import os
import re
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
import zlib
from pathlib import Path
from typing import Optional

XFA_NS = "http://www.xfa.org/schema/xfa-data/1.0/"
ET.register_namespace("xfa", XFA_NS)
PDF_MIN_VERSION = (1, 7)
MAX_PDF_BYTES = 64 * 1024 * 1024
MAX_PART_BYTES = 64 * 1024 * 1024
MAX_EDITS_BYTES = 8 * 1024 * 1024
_WS = b"\x00\t\n\f\r "
_DELIMS = b"()<>[]{}/%"
_NUM_RE = re.compile(rb"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")
_REF_RE = re.compile(rb"([+-]?\d+)\s+([+-]?\d+)\s+R(?=[\s/<>\[\]()%]|$)")


class XfaError(Exception):
    """A user-facing problem with the input or an edit."""


class PdfError(Exception):
    """The PDF does not have a structure this narrow editor can update."""


class PdfName(str):
    """A PDF name value (always includes its leading slash)."""

    def __new__(cls, value: str):
        text = str(value)
        if not text.startswith("/"):
            text = "/" + text
        return super().__new__(cls, text)


@dataclasses.dataclass(frozen=True)
class PdfRef:
    num: int
    gen: int = 0


class PdfStream:
    def __init__(self, dictionary: dict, raw: bytes, doc=None):
        self.dictionary = dictionary
        self.raw = raw
        self.doc = doc
        self._data = None

    def data(self) -> bytes:
        if self._data is None:
            self._data = _decode_stream_data(self.raw, self.dictionary, self.doc)
        return self._data


class _Parser:
    """A small PDF object lexer/parser (no encryption or content streams)."""

    MAX_DEPTH = 256

    def __init__(self, data: bytes, pos: int = 0, doc=None):
        self.data = data
        self.pos = pos
        self.doc = doc
        self.depth = 0

    def skip_ws(self) -> None:
        data = self.data
        while self.pos < len(data):
            ch = data[self.pos]
            if ch in _WS:
                self.pos += 1
                continue
            if ch == 0x25:  # % comment
                nl = data.find(b"\n", self.pos)
                self.pos = len(data) if nl < 0 else nl + 1
                continue
            break

    def _value(self, value):
        if self.doc is None:
            return value
        return self.doc.resolve(value)

    def parse_value(self):
        self.depth += 1
        if self.depth > self.MAX_DEPTH:
            self.depth -= 1
            raise PdfError(
                f"PDF object nesting exceeds {self.MAX_DEPTH} levels")
        try:
            return self._parse_value_inner()
        finally:
            self.depth -= 1

    def _parse_value_inner(self):
        self.skip_ws()
        data = self.data
        if self.pos >= len(data):
            raise PdfError("unexpected end of PDF")
        if data.startswith(b"<<", self.pos):
            return self.parse_dict()
        ch = data[self.pos]
        if ch == 0x5B:  # [
            return self.parse_array()
        if ch == 0x2F:  # /
            return self.parse_name()
        if ch == 0x28:  # (
            return self.parse_literal_string()
        if ch == 0x3C:  # <
            if data.startswith(b"<<", self.pos):
                return self.parse_dict()
            return self.parse_hex_string()
        m = _REF_RE.match(data, self.pos)
        if m:
            self.pos = m.end()
            return PdfRef(int(m.group(1)), int(m.group(2)))
        m = _NUM_RE.match(data, self.pos)
        if m:
            token = m.group(0)
            self.pos = m.end()
            if b"." in token:
                return float(token)
            return int(token)
        for word, value in ((b"true", True), (b"false", False), (b"null", None)):
            if data.startswith(word, self.pos):
                after = self.pos + len(word)
                if after == len(data) or data[after] in _WS + _DELIMS:
                    self.pos = after
                    return value
        raise PdfError(f"cannot parse PDF token at byte {self.pos}")

    def parse_name(self) -> PdfName:
        data = self.data
        if data[self.pos:self.pos + 1] != b"/":
            raise PdfError("expected a PDF name")
        self.pos += 1
        start = self.pos
        while self.pos < len(data) and data[self.pos] not in _WS + _DELIMS:
            self.pos += 1
        raw = data[start:self.pos]
        out = bytearray()
        i = 0
        while i < len(raw):
            if raw[i] == 0x23 and i + 2 < len(raw):
                try:
                    out.append(int(raw[i + 1:i + 3], 16))
                    i += 3
                    continue
                except ValueError:
                    pass
            out.append(raw[i])
            i += 1
        return PdfName(out.decode("latin-1"))

    def parse_dict(self) -> dict:
        data = self.data
        if not data.startswith(b"<<", self.pos):
            raise PdfError("expected a PDF dictionary")
        self.pos += 2
        out = {}
        while True:
            self.skip_ws()
            if data.startswith(b">>", self.pos):
                self.pos += 2
                return out
            key = self.parse_value()
            if not isinstance(key, PdfName):
                raise PdfError("PDF dictionary key is not a name")
            out[str(key)] = self.parse_value()

    def parse_array(self) -> list:
        data = self.data
        if data[self.pos:self.pos + 1] != b"[":
            raise PdfError("expected a PDF array")
        self.pos += 1
        out = []
        while True:
            self.skip_ws()
            if self.pos >= len(data):
                raise PdfError("unterminated PDF array")
            if data[self.pos] == 0x5D:
                self.pos += 1
                return out
            out.append(self.parse_value())

    def parse_literal_string(self) -> bytes:
        data = self.data
        if data[self.pos:self.pos + 1] != b"(":
            raise PdfError("expected a PDF string")
        self.pos += 1
        out = bytearray()
        depth = 1
        while self.pos < len(data):
            ch = data[self.pos]
            self.pos += 1
            if ch == 0x5C:  # backslash
                if self.pos >= len(data):
                    break
                esc = data[self.pos]
                self.pos += 1
                mapping = {
                    ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8,
                    ord("f"): 12, ord("("): 40, ord(")"): 41, ord("\\"): 92,
                }
                if esc in mapping:
                    out.append(mapping[esc])
                elif 0 <= esc - 48 <= 7:
                    digits = bytes([esc])
                    for _ in range(2):
                        if self.pos < len(data) and 48 <= data[self.pos] <= 55:
                            digits += data[self.pos:self.pos + 1]
                            self.pos += 1
                    out.append(int(digits, 8) & 0xFF)
                elif esc == 0x0D:
                    if data[self.pos:self.pos + 1] == b"\n":
                        self.pos += 1
                elif esc == 0x0A:
                    pass
                else:
                    out.append(esc)
                continue
            if ch == 0x28:
                depth += 1
                out.append(ch)
                continue
            if ch == 0x29:
                depth -= 1
                if depth == 0:
                    return bytes(out)
                out.append(ch)
                continue
            if ch == 0x0D:
                if data[self.pos:self.pos + 1] == b"\n":
                    self.pos += 1
                out.append(0x0A)
                continue
            out.append(ch)
        raise PdfError("unterminated PDF string")

    def parse_hex_string(self) -> bytes:
        data = self.data
        if data[self.pos:self.pos + 1] != b"<":
            raise PdfError("expected a PDF hex string")
        self.pos += 1
        chars = bytearray()
        closed = False
        while self.pos < len(data):
            ch = data[self.pos]
            self.pos += 1
            if ch == 0x3E:
                closed = True
                break
            if ch in _WS:
                continue
            if chr(ch) not in "0123456789abcdefABCDEF":
                raise PdfError("invalid PDF hex string")
            chars.append(ch)
        if not closed:
            raise PdfError("unterminated PDF hex string")
        if len(chars) % 2:
            chars.append(0x30)
        return bytes.fromhex(chars.decode("ascii"))

    def read_int(self) -> int:
        self.skip_ws()
        m = _NUM_RE.match(self.data, self.pos)
        if not m or b"." in m.group(0):
            raise PdfError("expected a PDF integer")
        self.pos = m.end()
        return int(m.group(0))

    def expect_word(self, word: bytes) -> None:
        self.skip_ws()
        if not self.data.startswith(word, self.pos):
            raise PdfError(f"expected PDF token {word!r}")
        after = self.pos + len(word)
        if after < len(self.data) and self.data[after] not in _WS + _DELIMS:
            raise PdfError(f"expected PDF token {word!r}")
        self.pos = after


def _pdf_name(name: str) -> bytes:
    raw = str(name).encode("latin-1")
    if raw.startswith(b"/"):
        raw = raw[1:]
    out = bytearray(b"/")
    for ch in raw:
        if ch < 0x21 or ch > 0x7E or ch in _DELIMS or ch == 0x23:
            out += f"#{ch:02X}".encode("ascii")
        else:
            out.append(ch)
    return bytes(out)


def _pdf_object(value) -> bytes:
    if isinstance(value, PdfName):
        return _pdf_name(value)
    if isinstance(value, PdfRef):
        return f"{value.num} {value.gen} R".encode("ascii")
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if value is None:
        return b"null"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, float):
        return repr(value).encode("ascii")
    if isinstance(value, bytes):
        return b"<" + value.hex().encode("ascii") + b">"
    if isinstance(value, list):
        return b"[" + b" ".join(_pdf_object(v) for v in value) + b"]"
    if isinstance(value, dict):
        body = b"".join(
            _pdf_name(key) + b" " + _pdf_object(value[key]) + b"\n"
            for key in value
        )
        return b"<<\n" + body + b">>"
    raise PdfError(f"cannot serialize PDF object {type(value).__name__}")


def _inflate_bounded(raw: bytes, limit: int = MAX_PART_BYTES) -> bytes:
    d = zlib.decompressobj()
    out = d.decompress(raw, limit + 1)
    if len(out) > limit:
        raise PdfError("compressed PDF stream exceeds the part budget")
    out += d.flush()
    if len(out) > limit:
        raise PdfError("compressed PDF stream exceeds the part budget")
    return out


def _apply_predictor(data: bytes, parms) -> bytes:
    if not isinstance(parms, dict):
        return data
    predictor = int(parms.get("/Predictor", 1) or 1)
    if predictor == 1:
        return data
    colors = int(parms.get("/Colors", 1) or 1)
    bits = int(parms.get("/BitsPerComponent", 8) or 8)
    columns = int(parms.get("/Columns", 1) or 1)
    row_len = (columns * colors * bits + 7) // 8
    bpp = max(1, (colors * bits + 7) // 8)
    if predictor == 2:
        if bits <= 0 or colors <= 0 or columns <= 0:
            raise PdfError("TIFF-predictor PDF stream has invalid parameters")
        if len(data) % row_len:
            raise PdfError("TIFF-predictor PDF stream has a partial row")
        rows = len(data) // row_len
        sample_count = columns * colors
        mask = (1 << bits) - 1
        if bits == 8:
            out = bytearray(data)
            for r in range(rows):
                base = r * row_len
                for i in range(colors, row_len):
                    out[base + i] = (out[base + i] + out[base + i - colors]) & 0xFF
            return bytes(out)
        out = bytearray()
        if bits % 8 == 0:
            sample_bytes = bits // 8
            for r in range(rows):
                row = data[r * row_len:(r + 1) * row_len]
                vals = [
                    int.from_bytes(row[i * sample_bytes:(i + 1) * sample_bytes], "big")
                    for i in range(sample_count)
                ]
                for i in range(colors, sample_count):
                    vals[i] = (vals[i] + vals[i - colors]) & mask
                out += b"".join(v.to_bytes(sample_bytes, "big") for v in vals)
            return bytes(out)
        total_bits = row_len * 8
        pad_bits = total_bits - sample_count * bits
        if pad_bits < 0:
            raise PdfError("TIFF-predictor PDF stream row is too short")
        for r in range(rows):
            row = data[r * row_len:(r + 1) * row_len]
            row_bits = int.from_bytes(row, "big")
            vals = []
            shift = total_bits - bits
            for _ in range(sample_count):
                vals.append((row_bits >> shift) & mask)
                shift -= bits
            for i in range(colors, sample_count):
                vals[i] = (vals[i] + vals[i - colors]) & mask
            packed = 0
            for value in vals:
                packed = (packed << bits) | value
            if pad_bits:
                packed = (packed << pad_bits) | (row_bits & ((1 << pad_bits) - 1))
            out += packed.to_bytes(row_len, "big")
        return bytes(out)
    if predictor < 10 or predictor > 15:
        raise PdfError(f"unsupported PDF predictor {predictor}")
    stride = row_len + 1
    if len(data) % stride:
        raise PdfError("PNG-predictor PDF stream has a partial row")
    out = bytearray()
    previous = bytearray(row_len)
    for r in range(0, len(data), stride):
        filt = data[r]
        row = bytearray(data[r + 1:r + 1 + row_len])
        if filt == 0:
            pass
        elif filt == 1:
            for i in range(bpp, row_len):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(row_len):
                row[i] = (row[i] + previous[i]) & 0xFF
        elif filt == 3:
            for i in range(row_len):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + previous[i]) // 2)) & 0xFF
        elif filt == 4:
            for i in range(row_len):
                left = row[i - bpp] if i >= bpp else 0
                above = previous[i]
                upper_left = previous[i - bpp] if i >= bpp else 0
                p = left + above - upper_left
                pa, pb, pc = abs(p - left), abs(p - above), abs(p - upper_left)
                if pa <= pb and pa <= pc:
                    pred = left
                elif pb <= pc:
                    pred = above
                else:
                    pred = upper_left
                row[i] = (row[i] + pred) & 0xFF
        else:
            raise PdfError(f"unsupported PNG predictor filter {filt}")
        out += row
        previous = row
    return bytes(out)


def _decode_stream_data(raw: bytes, dictionary: dict, doc=None) -> bytes:
    if dictionary.get("/F") is not None:
        raise PdfError("external-file PDF streams are not edited")
    filters = dictionary.get("/Filter")
    if doc is not None:
        filters = doc.resolve(filters)
    if filters is None:
        return raw
    if not isinstance(filters, list):
        filters = [filters]
    parms = dictionary.get("/DecodeParms")
    if doc is not None:
        parms = doc.resolve(parms)
    if parms is None:
        parms = [None] * len(filters)
    elif not isinstance(parms, list):
        parms = [parms]
    data = raw
    for i, filt in enumerate(filters):
        if doc is not None:
            filt = doc.resolve(filt)
        name = str(filt)
        if name in ("/FlateDecode", "/Fl"):
            data = _inflate_bounded(data)
            p = parms[i] if i < len(parms) else None
            if doc is not None:
                p = doc.resolve(p)
            data = _apply_predictor(data, p)
        elif name in ("/ASCIIHexDecode", "/AHx"):
            body = data.split(b">", 1)[0]
            body = b"".join(body.split())
            if len(body) % 2:
                body += b"0"
            data = bytes.fromhex(body.decode("ascii"))
        elif name in ("/ASCII85Decode", "/A85"):
            body = data.strip()
            if body.startswith(b"<~"):
                body = body[2:]
            if body.endswith(b"~>"):
                body = body[:-2]
            data = base64.a85decode(body)
        elif name in ("/RunLengthDecode", "/RL"):
            out = bytearray()
            i = 0
            while i < len(data):
                n = data[i]
                i += 1
                if n == 128:
                    break
                if n < 128:
                    chunk = data[i:i + n + 1]
                    if len(out) + len(chunk) > MAX_PART_BYTES:
                        raise PdfError("RunLengthDecode PDF stream exceeds the part budget")
                    out += chunk
                    i += n + 1
                else:
                    if i < len(data):
                        count = 257 - n
                        if len(out) + count > MAX_PART_BYTES:
                            raise PdfError("RunLengthDecode PDF stream exceeds the part budget")
                        out += bytes([data[i]]) * count
                        i += 1
            data = bytes(out)
        else:
            raise PdfError(f"unsupported PDF stream filter {name}")
    return data


def _parse_indirect(data: bytes, offset: int, doc=None):
    p = _Parser(data, offset, doc)
    num = p.read_int()
    gen = p.read_int()
    p.expect_word(b"obj")
    value = p.parse_value()
    p.skip_ws()
    if isinstance(value, dict) and data.startswith(b"stream", p.pos):
        p.pos += 6
        if data[p.pos:p.pos + 2] == b"\r\n":
            p.pos += 2
        elif data[p.pos:p.pos + 1] in (b"\r", b"\n"):
            p.pos += 1
        start = p.pos
        length = value.get("/Length")
        if doc is not None:
            try:
                length = doc.resolve(length)
            except Exception:
                length = None
        if isinstance(length, int) and length >= 0 and start + length <= len(data):
            raw = data[start:start + length]
        else:
            end = data.find(b"endstream", start)
            if end < 0:
                raise PdfError("PDF stream has no endstream marker")
            raw = data[start:end]
            if raw.endswith(b"\r\n"):
                raw = raw[:-2]
            elif raw.endswith(b"\r") or raw.endswith(b"\n"):
                raw = raw[:-1]
        return num, gen, PdfStream(value, raw, doc)
    return num, gen, value


def _xref_stream_entries(stream: PdfStream):
    dictionary = stream.dictionary
    if str(dictionary.get("/Type")) != "/XRef":
        raise PdfError("startxref does not point to an xref stream")
    data = _decode_stream_data(stream.raw, dictionary, None)
    widths = dictionary.get("/W")
    if not isinstance(widths, list) or len(widths) < 3:
        raise PdfError("xref stream has no valid /W array")
    widths = [int(w) for w in widths[:3]]
    size = int(dictionary.get("/Size", 0) or 0)
    index = dictionary.get("/Index", [0, size])
    if not isinstance(index, list) or len(index) % 2:
        raise PdfError("xref stream has an invalid /Index")
    row_len = sum(widths)
    if row_len <= 0:
        raise PdfError("xref stream has an empty /W")
    entries = {}
    pos = 0
    for j in range(0, len(index), 2):
        start, count = int(index[j]), int(index[j + 1])
        for i in range(count):
            row = data[pos:pos + row_len]
            pos += row_len
            if len(row) < row_len:
                raise PdfError("xref stream is truncated")
            fields = []
            cursor = 0
            for width in widths:
                fields.append(int.from_bytes(row[cursor:cursor + width], "big")
                              if width else None)
                cursor += width
            typ = fields[0] if fields[0] is not None else 1
            if typ == 0:
                entries[start + i] = (0, 0, 0)
            elif typ == 1:
                entries[start + i] = (1, int(fields[1] or 0), int(fields[2] or 0))
            elif typ == 2:
                entries[start + i] = (2, int(fields[1] or 0), int(fields[2] or 0))
            else:
                raise PdfError(f"unknown xref entry type {typ}")
    return entries


class PdfDocument:
    """Read enough of a PDF to update only one XFA datasets object."""

    def __init__(self, data: bytes):
        if len(data) > MAX_PDF_BYTES:
            raise PdfError("PDF exceeds the 64 MiB editor budget")
        if not data.startswith(b"%PDF-"):
            raise PdfError("not a PDF")
        self.data = data
        self.xref = {}
        self._cache = {}
        self.trailer = None
        self.startxref = None
        self._load_xref()
        if "/Encrypt" in self.trailer:
            raise PdfError("encrypted PDFs are not edited by this helper")
        if self._is_pdfa():
            raise PdfError(
                "PDF/A documents are never edited by this helper (E14)")

    def _read_startxref(self) -> int:
        matches = list(re.finditer(rb"startxref\s+(\d+)", self.data))
        if not matches:
            raise PdfError("PDF has no startxref")
        return int(matches[-1].group(1))

    def _parse_xref_section(self, offset: int):
        data = self.data
        p = _Parser(data, offset)
        p.skip_ws()
        if data.startswith(b"xref", p.pos):
            p.pos += 4
            entries = {}
            while True:
                p.skip_ws()
                if data.startswith(b"trailer", p.pos):
                    p.pos += 7
                    trailer = p.parse_value()
                    hybrid = trailer.get("/XRefStm")
                    if isinstance(hybrid, int):
                        hybrid_obj = _parse_indirect(data, hybrid, None)[2]
                        if not isinstance(hybrid_obj, PdfStream):
                            raise PdfError("hybrid /XRefStm does not point to a stream")
                        for key, value in _xref_stream_entries(hybrid_obj).items():
                            entries.setdefault(key, value)
                    return entries, trailer, None
                m = re.match(rb"(\d+)\s+(\d+)", data[p.pos:])
                if not m:
                    raise PdfError("invalid cross-reference subsection")
                start, count = int(m.group(1)), int(m.group(2))
                p.pos += m.end()
                for i in range(count):
                    p.skip_ws()
                    m2 = re.match(rb"(\d{10})\s+(\d{5})\s+([nf])", data[p.pos:])
                    if not m2:
                        raise PdfError("invalid cross-reference entry")
                    if m2.group(3) == b"n":
                        entries[start + i] = (1, int(m2.group(1)), int(m2.group(2)))
                    else:
                        entries[start + i] = (0, 0, 0)
                    p.pos += m2.end()
        num, gen, obj = _parse_indirect(data, offset, None)
        if not isinstance(obj, PdfStream) or str(obj.dictionary.get("/Type")) != "/XRef":
            raise PdfError("startxref does not point to a cross-reference table or stream")
        entries = _xref_stream_entries(obj)
        trailer = obj.dictionary
        hybrid = trailer.get("/XRefStm")
        if isinstance(hybrid, int):
            hybrid_entries = _xref_stream_entries(
                _parse_indirect(data, hybrid, None)[2]
            )
            for key, value in hybrid_entries.items():
                entries.setdefault(key, value)
        return entries, trailer, None

    def _load_xref(self) -> None:
        offset = self._read_startxref()
        self.startxref = offset
        seen = set()
        while offset is not None and offset not in seen:
            seen.add(offset)
            entries, trailer, _ = self._parse_xref_section(offset)
            for num, entry in entries.items():
                self.xref.setdefault(num, entry)
            if self.trailer is None:
                self.trailer = trailer
            if "/Encrypt" in trailer:
                raise PdfError("encrypted PDFs are not edited by this helper")
            prev = trailer.get("/Prev")
            offset = int(prev) if isinstance(prev, int) else None
        if self.trailer is None:
            raise PdfError("PDF has no trailer")

    def resolve(self, value):
        seen = 0
        while isinstance(value, PdfRef):
            value = self.get_object(value.num, value.gen)
            seen += 1
            if seen > 100:
                raise PdfError("too many indirect references")
        return value

    def get_object(self, num: int, gen: Optional[int] = None):
        num = int(num)
        if num in self._cache:
            return self._cache[num]
        entry = self.xref.get(num)
        if entry is None:
            raise PdfError(f"PDF object {num} is not in the cross-reference table")
        typ, second, third = entry
        if typ == 0:
            raise PdfError(f"PDF object {num} is free in the cross-reference table")
        if typ == 1:
            got_num, _got_gen, value = _parse_indirect(self.data, second, self)
            if got_num != num:
                raise PdfError(f"xref points to object {got_num}, expected {num}")
            self._cache[num] = value
            return value
        if typ == 2:
            stream = self.get_object(second)
            if not isinstance(stream, PdfStream):
                raise PdfError("object stream is not a PDF stream")
            data = stream.data()
            first = int(self.resolve(stream.dictionary.get("/First", 0)))
            count = int(self.resolve(stream.dictionary.get("/N", 0)))
            ticks = re.findall(rb"\d+", data[:first])
            if len(ticks) < 2 * count:
                raise PdfError("object stream header is truncated")
            pairs = [(int(ticks[i]), int(ticks[i + 1])) for i in range(0, 2 * count, 2)]
            if num not in {obj for obj, _off in pairs}:
                raise PdfError(f"object {num} is missing from its object stream")
            obj_index = int(third)
            if not 0 <= obj_index < len(pairs):
                obj_index = next(i for i, (obj, _o) in enumerate(pairs) if obj == num)
            obj_num, rel = pairs[obj_index]
            if obj_num != num:
                raise PdfError(f"object stream index mismatch for object {num}")
            value = _Parser(data, first + rel, self).parse_value()
            self._cache[num] = value
            return value
        raise PdfError(f"unsupported xref entry type {typ} for object {num}")

    def _is_pdfa(self) -> bool:
        try:
            root = self.catalog()
        except Exception:
            return False
        try:
            intents = self.resolve(root.get("/OutputIntents"))
            if isinstance(intents, list):
                for item in intents:
                    intent = self.resolve(item)
                    if (isinstance(intent, dict)
                            and str(intent.get("/S")) in ("/GTS_PDFA1", "/GTS_PDFA2")):
                        return True
        except Exception:
            pass
        try:
            meta = root.get("/Metadata")
            if meta is not None:
                meta_obj = self.resolve(meta)
                if isinstance(meta_obj, PdfStream):
                    data = meta_obj.data()
                elif isinstance(meta_obj, bytes):
                    data = meta_obj
                else:
                    data = b""
                if re.search(
                        rb"pdfaid\s*:\s*(?:part|conformance)\b"
                        rb"|www\.aiim\.org/pdfa/ns/id",
                        data, re.I):
                    return True
        except Exception:
            pass
        return False

    def _acroform_has_field_layer(self, acro: dict) -> bool:
        try:
            fields = self.resolve(acro.get("/Fields"))
        except Exception:
            return False
        if isinstance(fields, list) and fields:
            return True
        return acro.get("/V") is not None

    def catalog(self) -> dict:
        root = self.resolve(self.trailer.get("/Root"))
        if not isinstance(root, dict):
            raise PdfError("PDF trailer has no catalog")
        return root

    def xfa_packets(self):
        root = self.catalog()
        acro = self.resolve(root.get("/AcroForm"))
        if not isinstance(acro, dict):
            raise XfaError("this PDF has no /AcroForm")
        xfa = self.resolve(acro.get("/XFA"))
        if xfa is None:
            raise XfaError("this PDF has no XFA data (is it a plain AcroForm?)")
        if isinstance(xfa, PdfStream):
            raise XfaError(
                "this PDF stores its XFA as a single XDP stream; only the "
                "XFA packet-array form is editable"
            )
        if not isinstance(xfa, list) or len(xfa) % 2:
            raise XfaError("the XFA entry is not a valid packet array")
        if self._acroform_has_field_layer(acro):
            raise XfaError(
                "this PDF is a hybrid AcroForm+XFA form whose answers need "
                "AcroForm field updates; refusing to edit only the datasets "
                "packet (record manual-required)")
        packets = {}
        refs = {}
        for i in range(0, len(xfa), 2):
            name = self.resolve(xfa[i])
            if isinstance(name, bytes):
                name = name.decode("utf-8", "replace")
            elif isinstance(name, PdfName):
                name = str(name).lstrip("/")
            else:
                raise XfaError("the XFA array carries a non-text packet name")
            stream_ref = xfa[i + 1]
            if isinstance(stream_ref, PdfRef):
                stream = self.get_object(stream_ref.num, stream_ref.gen)
                ref = stream_ref
            else:
                stream = stream_ref
                ref = None
            if not isinstance(stream, PdfStream):
                raise XfaError(f"XFA packet {name!r} is not a stream")
            packets[str(name)] = stream
            refs[str(name)] = ref
        if "datasets" not in packets:
            raise XfaError("no 'datasets' packet in XFA")
        return packets, refs

    def page_count(self) -> int:
        root = self.catalog()
        pages = self.resolve(root.get("/Pages"))
        if not isinstance(pages, dict):
            raise PdfError("PDF has no page tree")
        count = self.resolve(pages.get("/Count"))
        if not isinstance(count, int):
            raise PdfError("PDF page tree has no valid /Count")
        return count


def _local(tag) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _element_children(el):
    return [child for child in el if isinstance(child.tag, str)]


def _data_root(root):
    data_el = None
    for child in _element_children(root):
        if _local(child.tag) == "data":
            data_el = child
            break
    if data_el is None:
        raise XfaError("the datasets packet has no xfa:data element")
    children = _element_children(data_el)
    if len(children) == 1:
        return children[0], _local(children[0].tag)
    return data_el, None


def _serialize(root) -> bytes:
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    # ElementTree writes a CR as a literal CR; the next XML parse would fold
    # it to LF, so preserve it as a character reference.
    return xml.replace(b"\r", b"&#13;")


def _xml_escape_text(value: str) -> str:
    return (value.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\r", "&#13;"))


def _xml_start_tag_end(raw: bytes, start: int) -> int:
    quote = None
    i = start + 1
    while i < len(raw):
        ch = raw[i:i + 1]
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in (b'"', b"'"):
            quote = ch
        elif ch == b">":
            return i + 1
        i += 1
    raise XfaError("the datasets packet has an unterminated XML tag")


def _xml_layout_tree(raw: bytes) -> dict:
    """Element tree with byte offsets, parsed by expat (comments/PIs preserved)."""
    parser = expat.ParserCreate()
    stack = []
    roots = []

    def start(name, attrs):
        idx = parser.CurrentByteIndex
        tag_end = _xml_start_tag_end(raw, idx)
        qname = name
        local = qname.rsplit(":", 1)[-1]
        segment = raw[idx:tag_end]
        self_closing = bool(re.search(rb"/\s*>$", segment))
        node = {"name": local, "qname": qname, "start": idx,
                "open_end": tag_end, "end": None,
                "self_closing": self_closing, "children": []}
        if stack:
            stack[-1]["children"].append(node)
        else:
            roots.append(node)
        stack.append(node)

    def end(name):
        idx = parser.CurrentByteIndex
        if stack:
            node = stack.pop()
            node["end"] = idx

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise XfaError(f"the datasets packet is not valid XML: {exc}") from exc
    if not roots:
        raise XfaError("the datasets packet is empty")
    return roots[0]


def _xml_leaf_layout(root):
    """path -> layout node for every leaf, matching `_walk_leaves` indices."""
    out = {}

    def walk(node, prefix=()):
        children = node["children"]
        if not children:
            if prefix:
                out["/".join(prefix)] = node
            return
        counts = {}
        for child in children:
            counts[child["name"]] = counts.get(child["name"], 0) + 1
        seen = {}
        for child in children:
            name = child["name"]
            seen[name] = seen.get(name, 0) + 1
            segment = name if counts[name] == 1 else f"{name}[{seen[name]}]"
            walk(child, prefix + (segment,))

    walk(root)
    return out


def _serialize_leaf_edits(raw: bytes, targets: dict) -> bytes:
    """Replace only the edited leaf text spans, preserving all other XML bytes."""
    tree = _xml_layout_tree(raw)
    data_node = None
    for child in tree["children"]:
        if child["name"] == "data":
            data_node = child
            break
    if data_node is None:
        raise XfaError("the datasets packet has no xfa:data element")
    root_node = data_node["children"][0] if len(data_node["children"]) == 1 else data_node
    spans = _xml_leaf_layout(root_node)
    edits = []
    for path, value in targets.items():
        node = spans.get(path)
        if node is None:
            raise XfaError(f"internal check failed: field {path!r} has no XML span")
        if node["self_closing"]:
            if not value:
                continue
            open_tag = raw[node["start"]:node["open_end"]]
            m = re.match(rb"<\s*([^\s/>]+)", open_tag)
            qname = m.group(1) if m else node["qname"].encode("utf-8")
            fixed = re.sub(rb"/\s*>$", b">", open_tag)
            replacement = (fixed + _xml_escape_text(value).encode("utf-8")
                           + b"</" + qname + b">")
            edits.append((node["start"], node["open_end"], replacement))
        else:
            replacement = _xml_escape_text(value).encode("utf-8")
            edits.append((node["open_end"], node["end"], replacement))
    out = bytearray()
    cursor = 0
    for start, end, replacement in sorted(edits, key=lambda item: item[0]):
        if start < cursor:
            raise XfaError("internal check failed: overlapping XML edits")
        out += raw[cursor:start]
        out += replacement
        cursor = end
    out += raw[cursor:]
    return bytes(out)


def _walk_leaves(el, prefix=()):
    children = _element_children(el)
    if not children:
        if prefix:
            yield "/".join(prefix), el
        return
    counts = {}
    for child in children:
        name = _local(child.tag)
        counts[name] = counts.get(name, 0) + 1
    seen = {}
    for child in children:
        name = _local(child.tag)
        seen[name] = seen.get(name, 0) + 1
        segment = name if counts[name] == 1 else f"{name}[{seen[name]}]"
        yield from _walk_leaves(child, prefix + (segment,))


def _leaves(root):
    return list(_walk_leaves(root))


def _normalize_query(query: str, single_root_tag) -> str:
    q = query.strip().replace("\\", "/").strip("/")
    parts = [part for part in q.split("/") if part]
    if parts and parts[0] == "datasets":
        parts = parts[1:]
    if parts and parts[0] in ("data", "xfa:data"):
        parts = parts[1:]
    if parts and single_root_tag and parts[0].split("[")[0] == single_root_tag:
        parts = parts[1:]
    return "/".join(parts)


def _strip_indices(path: str) -> str:
    return re.sub(r"\[\d+\]", "", path)


def find_leaf(root_el, single_root_tag, query: str):
    q = _normalize_query(query, single_root_tag)
    if not q:
        raise XfaError("empty field path")
    leaves = _leaves(root_el)
    candidates = [pair for pair in leaves if pair[0] == q]
    if not candidates:
        candidates = [pair for pair in leaves if pair[0].endswith("/" + q)]
    if not candidates:
        candidates = [
            pair for pair in leaves
            if _strip_indices(pair[0]) == q
            or _strip_indices(pair[0]).endswith("/" + q)
        ]
    seen = set()
    unique = []
    for path, el in candidates:
        if path not in seen:
            seen.add(path)
            unique.append((path, el))
    if not unique:
        raise XfaError(
            f"no field matches {query!r}; run 'list' to see the available paths"
        )
    if len(unique) > 1:
        listing = "\n  ".join(path for path, _el in unique[:20])
        raise XfaError(
            f"{query!r} matches {len(unique)} fields; use a full path or add an "
            f"index such as [1]:\n  {listing}"
        )
    return unique[0]


def _value_text(el) -> str:
    return el.text or ""


def _preview(value: str, width: int = 100) -> str:
    text = value.replace("\r", "\\r").replace("\n", "\\n")
    return text if len(text) <= width else text[:width - 1] + "…"


def _initial_leaf_values(datasets_root):
    root_el, single = _data_root(datasets_root)
    return root_el, single, dict(_leaves(root_el))


def _read_regular_bytes(path, limit: int, what: str) -> bytes:
    """Read one regular file under a byte cap; refuse links, FIFOs and devices."""
    p = Path(path)
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        fd = os.open(p, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise XfaError(f"{what} is a symlink or path loop; refusing {p}") from exc
        raise XfaError(f"could not read {what} {p}: {exc}") from exc
    try:
        try:
            st = os.fstat(fd)
        except OSError as exc:
            raise XfaError(f"could not inspect {what} {p}: {exc}") from exc
        if not stat.S_ISREG(st.st_mode):
            raise XfaError(f"{what} is not a regular file: {p}")
        if st.st_size > limit:
            raise XfaError(f"{what} exceeds the {limit // (1024 * 1024)} MiB read budget: {p}")
        chunks = []
        total = 0
        while total <= limit:
            try:
                block = os.read(fd, min(1 << 20, limit + 1 - total))
            except OSError as exc:
                raise XfaError(f"could not read {what} {p}: {exc}") from exc
            if not block:
                break
            chunks.append(block)
            total += len(block)
        if total > limit:
            raise XfaError(f"{what} exceeds the {limit // (1024 * 1024)} MiB read budget: {p}")
        return b"".join(chunks)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _load_reader(path):
    data = _read_regular_bytes(path, MAX_PDF_BYTES, "PDF")
    try:
        doc = PdfDocument(data)
    except PdfError as exc:
        raise XfaError(f"could not open {path}: {exc}") from exc
    return doc


def _read_datasets(doc):
    packets, refs = doc.xfa_packets()
    stream = packets["datasets"]
    ref = refs.get("datasets")
    if ref is None:
        raise XfaError(
            "the datasets packet is stored directly in the XFA array; this "
            "helper only updates an indirect datasets stream"
        )
    raw = stream.data()
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise XfaError(f"the datasets packet is not valid XML: {exc}") from exc
    return packets, refs, stream, ref, root


def _text_value(value, where: str) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        raise XfaError(
            f"{where}: boolean values are ambiguous in XFA; pass the exact "
            "form value as a string (for example \"0\", \"1\" or \"Yes\")"
        )
    if isinstance(value, (str, int, float)):
        return str(value)
    raise XfaError(f"{where}: value must be a string or number")


def _collect_edits(args):
    edits = []
    for item in args.set or []:
        if "=" not in item:
            raise XfaError(
                f"--set expects PATH=VALUE, got {item!r}; use --edits for "
                "values that contain '=' or are multi-line"
            )
        path, _sep, value = item.partition("=")
        if not path.strip():
            raise XfaError(f"--set has an empty path: {item!r}")
        edits.append((path, value))
    if args.edits:
        try:
            raw = _read_regular_bytes(args.edits, MAX_EDITS_BYTES, "edits file")
            payload = json.loads(raw.decode("utf-8"))
        except XfaError:
            raise
        except Exception as exc:
            raise XfaError(f"could not read edits file {args.edits}: {exc}") from exc
        if isinstance(payload, dict):
            for path, value in payload.items():
                edits.append((str(path), _text_value(value, str(path))))
        elif isinstance(payload, list):
            for entry in payload:
                if (not isinstance(entry, dict) or "path" not in entry
                        or "value" not in entry):
                    raise XfaError(
                        "edits JSON list entries must be objects with a 'path' "
                        "and 'value'"
                    )
                if entry["value"] is None:
                    raise XfaError(
                        f"{entry['path']}: value must be a string or number, got null"
                    )
                edits.append(
                    (str(entry["path"]), _text_value(entry["value"], str(entry["path"])))
                )
        else:
            raise XfaError("edits JSON must be an object or a list of objects")
    if args.lastupdate:
        edits.append(("lastupdate", args.lastupdate))
    if not edits:
        raise XfaError("nothing to change; use --set, --edits or --lastupdate")
    return edits


def _pdf_version(header: bytes):
    match = re.match(rb"%PDF-(\d+)\.(\d+)", header)
    if not match:
        return (0, 0)
    return (int(match.group(1)), int(match.group(2)))


def _header_at_version(data: bytes) -> bytes:
    version = _pdf_version(data[:16])
    if version[0] == 0:
        raise PdfError("the PDF has no version header")
    if version >= PDF_MIN_VERSION:
        return data
    return b"%PDF-1.7" + data[8:]


def _new_xref_stream(
    doc: PdfDocument,
    dataset_ref: PdfRef,
    dataset_bytes: bytes,
    *,
    header_data: bytes,
) -> bytes:
    if dataset_ref.gen < 0 or dataset_ref.gen > 65535:
        raise PdfError("dataset object generation does not fit the xref stream")
    out = bytearray(header_data)
    if out and out[-1] not in (0x0A, 0x0D):
        out += b"\n"
    dataset_offset = len(out)
    out += f"{dataset_ref.num} {dataset_ref.gen} obj\n".encode("ascii")
    out += dataset_bytes
    out += b"\nendobj\n"
    xref_num = max(max(doc.xref, default=0),
                   int(doc.trailer.get("/Size", 0) or 0) - 1) + 1
    if xref_num <= 0 or xref_num > 0xFFFFFFFF:
        raise PdfError("no usable object number for the new xref stream")
    xref_offset = len(out)
    if dataset_offset > 0xFFFFFFFF or xref_offset > 0xFFFFFFFF:
        raise PdfError("PDF offset exceeds the supported 32-bit xref width")
    rows = b"".join([
        bytes([1]) + dataset_offset.to_bytes(4, "big")
        + dataset_ref.gen.to_bytes(2, "big"),
        bytes([1]) + xref_offset.to_bytes(4, "big") + b"\x00\x00",
    ])
    compressed = zlib.compress(rows, 9)
    xref_dict = {
        "/Type": PdfName("/XRef"),
        "/Filter": PdfName("/FlateDecode"),
        "/Length": len(compressed),
        "/W": [1, 4, 2],
        "/Index": [dataset_ref.num, 1, xref_num, 1],
        "/Size": xref_num + 1,
        "/Prev": doc.startxref,
    }
    if "/Root" in doc.trailer:
        xref_dict["/Root"] = doc.trailer["/Root"]
    if "/Info" in doc.trailer:
        xref_dict["/Info"] = doc.trailer["/Info"]
    if "/ID" in doc.trailer:
        xref_dict["/ID"] = doc.resolve(doc.trailer["/ID"])
    out += f"{xref_num} 0 obj\n".encode("ascii")
    out += _pdf_object(xref_dict)
    out += b"\nstream\n" + compressed + b"\nendstream\nendobj\n"
    out += b"startxref\n" + str(xref_offset).encode("ascii") + b"\n%%EOF\n"
    return bytes(out)


def _replace_dataset_stream(doc: PdfDocument, ref: PdfRef, stream: PdfStream,
                            xml: bytes) -> bytes:
    if stream.dictionary.get("/F") is not None:
        raise XfaError("the datasets packet is an external-file stream; refusing to edit")
    compressed = zlib.compress(xml, 9)
    new_dict = dict(stream.dictionary)
    for key in ("/Filter", "/DecodeParms", "/Length", "/DL", "/F", "/FFilter",
                "/FDecodeParms"):
        new_dict.pop(key, None)
    new_dict["/Filter"] = PdfName("/FlateDecode")
    new_dict["/Length"] = len(compressed)
    object_bytes = _pdf_object(new_dict) + b"\nstream\n" \
        + compressed + b"\nendstream"
    return _new_xref_stream(doc, ref, object_bytes,
                            header_data=_header_at_version(doc.data))


def _write_atomic(path: Path, data: bytes, mode_source: Optional[Path] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".xfa-edit-", suffix=".pdf", dir=str(path.parent)
    )
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        tmp.write_bytes(data)
        if mode_source is not None:
            os.chmod(tmp, mode_source.stat().st_mode & 0o777)
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def cmd_list(args):
    doc = _load_reader(args.input)
    _packets, _refs, _stream, _ref, root = _read_datasets(doc)
    root_el, _single, _values = _initial_leaf_values(root)
    for path, el in _leaves(root_el):
        value = _value_text(el)
        if args.nonempty and not value.strip():
            continue
        if args.paths_only:
            print(path)
        else:
            print(f"{path}\t{_preview(value)}")


def cmd_get(args):
    doc = _load_reader(args.input)
    _packets, _refs, _stream, _ref, root = _read_datasets(doc)
    root_el, single, _values = _initial_leaf_values(root)
    path, el = find_leaf(root_el, single, args.path)
    if args.show_path:
        print(path)
    print(_value_text(el))


def cmd_set(args):
    input_path = Path(args.input)
    output_path = Path(args.output)
    in_place = output_path.resolve() == input_path.resolve()
    if in_place and not args.in_place:
        raise XfaError(
            "refusing to overwrite the input PDF; pass a different output "
            "path or add --in-place"
        )
    if not input_path.is_file():
        raise XfaError(f"input file not found: {input_path}")
    doc = _load_reader(input_path)
    packets, _refs, stream, ref, datasets_root = _read_datasets(doc)
    root_el, single, before_leaves = _initial_leaf_values(datasets_root)
    targets = {}
    changes = []
    for query, value in _collect_edits(args):
        path, el = find_leaf(root_el, single, query)
        if path in targets and targets[path] != value:
            raise XfaError(
                f"two edits for the same field {path!r} with different values"
            )
        targets[path] = value
        old = _value_text(el)
        if old != value:
            changes.append((path, old, value))

    if not changes:
        data = _header_at_version(doc.data)
        if output_path.resolve() != input_path.resolve() or data != doc.data:
            _write_atomic(output_path, data, input_path)
        print("No values changed; the requested edits were already present.")
        return

    before_values = {path: _value_text(el) for path, el in before_leaves.items()}
    for path, value in targets.items():
        el = before_leaves[path]
        el.text = None if value == "" else value
    after_leaves = {path: _value_text(el) for path, el in _leaves(root_el)}
    expected = dict(before_values)
    for path, value in targets.items():
        expected[path] = value or ""
    if after_leaves != expected:
        raise XfaError(
            "internal check failed: serializing the XML changed fields other "
            "than the requested ones"
        )
    xml = _serialize_leaf_edits(stream.data(), targets)
    new_data = _replace_dataset_stream(doc, ref, stream, xml)
    if new_data[8:len(doc.data)] != doc.data[8:]:
        raise XfaError(
            "internal check failed: the update changed original PDF bytes "
            "outside the version header"
        )

    try:
        check = PdfDocument(new_data)
        check_packets, _ = check.xfa_packets()
        check_stream = check_packets["datasets"]
        check_xml = ET.fromstring(check_stream.data())
        check_root, _single, _check_elements = _initial_leaf_values(check_xml)
        check_leaves = {
            path: _value_text(el) for path, el in _leaves(check_root)
        }
        if check_leaves != expected:
            raise XfaError(
                "verification failed: the written datasets packet does not "
                "match the expected field values"
            )
        if set(check_packets) != set(packets):
            raise XfaError("verification failed: XFA packet names changed")
        for name, old_stream in packets.items():
            if name == "datasets":
                continue
            if old_stream.data() != check_packets[name].data():
                raise XfaError(
                    f"verification failed: non-datasets XFA packet {name!r} changed"
                )
        if check.page_count() != doc.page_count():
            raise XfaError("verification failed: page count changed")
        if _pdf_version(check.data[:16]) < PDF_MIN_VERSION:
            raise XfaError("verification failed: output PDF header is below 1.7")
    except PdfError as exc:
        raise XfaError(f"verification failed: {exc}") from exc

    _write_atomic(output_path, new_data, input_path)
    print(f"Wrote {output_path} ({len(changes)} field(s) changed).")
    for path, old, new in changes:
        print(f"\n{path}")
        print(f"  - {_preview(old, 120)}")
        print(f"  + {_preview(new, 120)}")
    print("\nVerified: datasets values match; all other XFA packets unchanged; "
          "page count unchanged; PDF header >= 1.7.")


def cmd_diff(args):
    before = _load_reader(args.before)
    after = _load_reader(args.after)
    b_packets, _br = before.xfa_packets()
    a_packets, _ar = after.xfa_packets()
    b_xml = _read_datasets(before)[4]
    a_xml = _read_datasets(after)[4]
    b_root_el = _initial_leaf_values(b_xml)[0]
    a_root_el = _initial_leaf_values(a_xml)[0]
    before_fields = {path: _value_text(el) for path, el in _leaves(b_root_el)}
    after_fields = {path: _value_text(el) for path, el in _leaves(a_root_el)}
    changed = []
    added = []
    removed = []
    for path in sorted(set(before_fields) | set(after_fields)):
        if path not in before_fields:
            added.append((path, after_fields[path]))
        elif path not in after_fields:
            removed.append((path, before_fields[path]))
        elif before_fields[path] != after_fields[path]:
            changed.append((path, before_fields[path], after_fields[path]))
    bdata = {name: stream.data() for name, stream in b_packets.items()}
    adata = {name: stream.data() for name, stream in a_packets.items()}
    packet_changes = sorted(
        name for name in set(bdata) | set(adata)
        if bdata.get(name) != adata.get(name)
    )
    if args.json:
        print(json.dumps({
            "changed": [
                {"path": path, "before": old, "after": new}
                for path, old, new in changed
            ],
            "added": [{"path": path, "value": value} for path, value in added],
            "removed": [{"path": path, "value": value} for path, value in removed],
            "packets_changed": packet_changes,
            "before_pages": before.page_count(),
            "after_pages": after.page_count(),
        }, ensure_ascii=False, indent=2))
        return
    print(f"{len(changed)} changed field(s), {len(added)} added, {len(removed)} removed.")
    for path, old, new in changed:
        print(f"\n{path}")
        if args.show_values:
            print(f"  BEFORE: {old}")
            print(f"  AFTER : {new}")
        else:
            print(f"  - {_preview(old, 120)}")
            print(f"  + {_preview(new, 120)}")
    for path, value in added:
        print(f"\nADDED {path}\n  + {_preview(value, 120)}")
    for path, value in removed:
        print(f"\nREMOVED {path}\n  - {_preview(value, 120)}")
    print("\nXFA packets that differ:")
    for name in packet_changes:
        print(f"  {name} ({len(bdata.get(name, b''))} -> {len(adata.get(name, b''))} bytes)")
    if before.page_count() != after.page_count():
        print(f"\nPage count differs: {before.page_count()} -> {after.page_count()}")


def build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Read, edit and audit only the XFA 'datasets' packet of a "
            "fillable dynamic XFA PDF."
        ),
        epilog=(
            "This helper refuses plain PDFs, figures, AcroForm-only files, "
            "single-XDP XFA streams, encrypted, non-regular and over-budget "
            "inputs. Edits are written as an incremental PDF update; use an "
            "XFA-capable viewer to render."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="list form fields and current values")
    p_list.add_argument("input")
    p_list.add_argument("--nonempty", action="store_true")
    p_list.add_argument("--paths-only", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_get = sub.add_parser("get", help="print one field value")
    p_get.add_argument("input")
    p_get.add_argument("path")
    p_get.add_argument("--show-path", action="store_true")
    p_get.set_defaults(func=cmd_get)

    p_set = sub.add_parser("set", help="change one or more XFA answer fields")
    p_set.add_argument("input")
    p_set.add_argument("output")
    p_set.add_argument("--set", action="append", metavar="PATH=VALUE")
    p_set.add_argument("--edits", metavar="FILE.json")
    p_set.add_argument("--lastupdate", metavar="DATE")
    p_set.add_argument("--in-place", action="store_true")
    p_set.set_defaults(func=cmd_set)

    p_diff = sub.add_parser("diff", help="compare two XFA PDFs")
    p_diff.add_argument("before")
    p_diff.add_argument("after")
    p_diff.add_argument("--json", action="store_true")
    p_diff.add_argument("--show-values", action="store_true")
    p_diff.set_defaults(func=cmd_diff)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except (XfaError, PdfError) as exc:
        print(f"xfa_edit: error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover
        print(f"xfa_edit: error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
