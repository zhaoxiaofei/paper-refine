# -*- coding: utf-8 -*-
"""Low-level raw PDF object/stream/token helpers for the XFA scanner.

Split out of p03_report_cli.py to keep the maintained part under the 10,000
line cap while giving the XFA scanner one place for indirect-object,
generation-aware reference, stream-length and /XFA array parsing.
"""
from __future__ import annotations

import re


def _pdf_balanced_dict_end(data: bytes, start: int):
    """Index just after the `>>` matching the dict at `start`, or None."""
    if not data.startswith(b"<<", start):
        return None
    depth = 0
    i = start
    while i < len(data) - 1:
        pair = data[i:i + 2]
        if pair == b"<<":
            depth += 1
            i += 2
            continue
        if pair == b">>":
            depth -= 1
            i += 2
            if depth == 0:
                return i
            continue
        ch = data[i]
        if ch == 0x25:  # comment
            nl = data.find(b"\n", i)
            i = len(data) if nl < 0 else nl + 1
            continue
        if ch == 0x28:  # literal string
            p_depth = 1
            i += 1
            while i < len(data) and p_depth:
                c = data[i]
                if c == 0x5C:
                    i += 2
                    continue
                if c == 0x28:
                    p_depth += 1
                elif c == 0x29:
                    p_depth -= 1
                i += 1
            continue
        if ch == 0x3C:  # hex string
            gt = data.find(b">", i + 1)
            i = len(data) if gt < 0 else gt + 1
            continue
        i += 1
    return None

def _pdf_stream_dict_at(data: bytes, stream_start: int):
    """The `<<...>>` dictionary immediately before a `stream` keyword, or None."""
    pos = stream_start
    while True:
        pos = data.rfind(b"<<", 0, pos)
        if pos < 0:
            return None
        end = _pdf_balanced_dict_end(data, pos)
        if end is not None and end <= stream_start \
                and not data[end:stream_start].strip():
            return data[pos:end]
        if pos == 0:
            return None

def _pdf_object_table(data: bytes) -> dict:
    """{object number: raw body} for every object, scalar/name included."""
    return {num: data[start:end] for num, start, end in _pdf_object_body_spans(data)}

def _pdf_dict_indirect_ref(dict_bytes, key: bytes):
    """The object number of a dictionary value written as `N G R`, or None."""
    if not dict_bytes: return None
    m = re.search(rb"/" + re.escape(key) + rb"(?=[\s/<\[])", dict_bytes)
    if not m: return None
    i = m.end()
    while i < len(dict_bytes) and dict_bytes[i:i + 1] in b"\x00\t\n\x0c\r ": i += 1
    rm = re.match(rb"(\d+)\s+(\d+)\s+R\b", dict_bytes[i:])
    return _pdf_small_int(rm.group(1)) if rm else None

def _pdf_dict_int(dict_bytes, key: bytes, objects=None):
    if not dict_bytes: return None
    ref = _pdf_dict_indirect_ref(dict_bytes, key)
    if ref is not None:
        body = objects.get(ref) if objects else None
        return _pdf_small_int(bytes(body).strip()) if body is not None else None
    m = re.search(rb"/" + re.escape(key) + rb"\s+(\d+)(?!\s+\d+\s+R)", dict_bytes)
    return _pdf_small_int(m.group(1)) if m else None

def _pdf_dict_value_span(dict_bytes, key: bytes):
    """(start, end) of a dictionary value token, or None."""
    if not dict_bytes: return None
    m = re.search(rb"/" + re.escape(key) + rb"(?=[\s/<\[])", dict_bytes)
    if not m: return None
    i = m.end()
    while i < len(dict_bytes) and dict_bytes[i:i + 1] in b"\x00\t\n\f\r ": i += 1
    if i >= len(dict_bytes): return None
    if dict_bytes.startswith(b"<<", i):
        end = _pdf_balanced_dict_end(dict_bytes, i)
        return (i, end) if end is not None else None
    if dict_bytes[i:i + 1] == b"[":
        depth = 0
        k = i
        while k < len(dict_bytes):
            ch = dict_bytes[k:k + 1]
            if ch == b"[": depth += 1
            elif ch == b"]":
                depth -= 1
                if depth == 0: return (i, k + 1)
            elif ch in (b"(", b"<"):
                # Skip strings/dicts inside an array conservatively.
                if ch == b"(":
                    pd = 1
                    k += 1
                    while k < len(dict_bytes) and pd:
                        if dict_bytes[k:k + 1] == b"\\":
                            k += 2
                            continue
                        if dict_bytes[k:k + 1] == b"(": pd += 1
                        elif dict_bytes[k:k + 1] == b")": pd -= 1
                        k += 1
                    continue
                end = _pdf_balanced_dict_end(dict_bytes, k)
                if end is not None: k = end
                else: k += 1
                continue
            k += 1
        return None
    m2 = re.match(rb"/[^\s/<>\[\]()%]+", dict_bytes[i:])
    if m2: return (i, i + m2.end())
    m3 = re.match(rb"(?:\d+\.\d*|\.\d+|\d+|true|false|null)", dict_bytes[i:])
    if m3: return (i, i + m3.end())
    return None

def _pdf_stream_raw(data: bytes, start: int, dict_bytes, objects=None):
    """The raw bytes of a stream starting after its `stream` keyword."""
    length = _pdf_dict_int(dict_bytes, b"Length", objects)
    if length is not None and start + length <= len(data):
        return data[start:start + length]
    end = data.find(b"endstream", start)
    if end < 0:
        return None
    raw = data[start:end]
    if raw.endswith(b"\r\n"):
        raw = raw[:-2]
    elif raw.endswith(b"\r") or raw.endswith(b"\n"):
        raw = raw[:-1]
    return raw

def _pdf_small_int(token, max_digits: int = 18):
    """A small non-negative integer from a PDF token, or None.

    `int()` on a digit string longer than CPython's 4300-digit limit raises
    ValueError, and a non-numeric header token does too; both aborted xfa-export
    with a traceback on a malformed object stream (F79).
    """
    if token is None:
        return None
    raw = token if isinstance(token, bytes) else str(token).encode("ascii", "ignore")
    raw = raw.strip()
    if not re.fullmatch(rb"\d{1," + str(int(max_digits)).encode() + rb"}", raw):
        return None
    return int(raw)

def _pdf_indirect_scalar(data: bytes, num: int, gen=None):
    """The scalar integer body of object `num` (optionally generation `gen`)."""
    num_ascii = str(int(num)).encode("ascii")
    if gen is None:
        pat = rb"(?<![\d.])" + num_ascii + rb"\s+\d+\s+obj\b"
    else:
        pat = (rb"(?<![\d.])" + num_ascii + rb"\s+"
               + str(int(gen)).encode("ascii") + rb"\s+obj\b")
    for m in re.finditer(pat, data):
        tail = data[m.end():m.end() + 256].lstrip(b"\x00\t\n\x0c\r ")
        vm = re.match(rb"(\d+)\b", tail)
        if vm:
            return _pdf_small_int(vm.group(1))
    return None

def _pdf_stream_length(data: bytes, dict_bytes):
    """Resolve a stream /Length, including an indirect `N G R` reference."""
    length = _pdf_dict_int(dict_bytes, b"Length")
    if length is not None:
        return length
    if not dict_bytes:
        return None
    m = re.search(rb"/Length\s+(\d+)\s+(\d+)\s+R\b", dict_bytes)
    if not m:
        return None
    num = _pdf_small_int(m.group(1))
    gen = _pdf_small_int(m.group(2))
    if num is None:
        return None
    return _pdf_indirect_scalar(data, num, gen)

def _pdf_object_end(data: bytes, start: int) -> int:
    """Index of the `endobj` ending the object whose body begins at `start`."""
    stream_match = re.search(rb"(?<!end)stream(?:\r\n|\r|\n)", data[start:])
    first_end = data.find(b"endobj", start)
    if stream_match is not None:
        stream_kw = start + stream_match.start()
        if first_end < 0 or stream_kw < first_end:
            dict_bytes = _pdf_stream_dict_at(data, stream_kw)
            raw_start = start + stream_match.end()
            length = _pdf_stream_length(data, dict_bytes)
            if length is not None and length >= 0 and raw_start + length <= len(data):
                raw = data[raw_start:raw_start + length]
            else:
                raw = _pdf_stream_raw(data, raw_start, dict_bytes)
            scan_from = raw_start + (len(raw) if raw is not None else 0)
            end = data.find(b"endobj", scan_from)
            return end if end >= 0 else len(data)
    return first_end if first_end >= 0 else len(data)

def _pdf_object_entries(data: bytes) -> list:
    """[(number, generation, body_start, body_end)] for every indirect object."""
    entries = []
    cursor = 0
    while cursor < len(data):
        m = re.search(rb"(\d+)\s+(\d+)\s+obj\b", data[cursor:])
        if not m:
            break
        if len(m.group(1)) > 18 or len(m.group(2)) > 18:
            cursor += m.end()
            continue
        num = _pdf_small_int(m.group(1))
        gen = _pdf_small_int(m.group(2))
        if num is None or gen is None:
            cursor += m.end()
            continue
        start = cursor + m.end()
        end = _pdf_object_end(data, start)
        entries.append((num, gen, start, end))
        cursor = end + 6 if end < len(data) else len(data)
    return entries

def _pdf_object_body_spans(data: bytes) -> list:
    return [(num, start, end) for num, _gen, start, end in _pdf_object_entries(data)]

def _pdf_object_table_with_generations(data: bytes) -> dict:
    return {(num, gen): data[start:end]
            for num, gen, start, end in _pdf_object_entries(data)}

def _pdf_ref_body(raw_gen: dict, objs: dict, num, gen):
    """Look up a PDF reference; generation-matched raw object first, then ObjStm."""
    if num is None:
        return None
    if gen is not None:
        body = raw_gen.get((num, gen))
        if body is not None:
            return body
    return objs.get(num)

def _pdf_literal_string(buf: bytes, start: int):
    """Decode one PDF literal string starting at `(`; returns (bytes, new_pos)."""
    i = start + 1
    depth = 1
    out = bytearray()
    while i < len(buf) and depth:
        c = buf[i]
        if c == 0x5C:  # backslash escape
            i += 1
            if i >= len(buf):
                break
            e = buf[i]
            if e in b"nrtbf":
                out.append({ord("n"): 10, ord("r"): 13, ord("t"): 9,
                            ord("b"): 8, ord("f"): 12}[e])
                i += 1
            elif e in b"01234567":
                j = i
                while j < len(buf) and j - i < 3 and buf[j] in b"01234567":
                    j += 1
                try:
                    out.append(int(buf[i:j], 8) & 0xFF)
                except ValueError:
                    pass
                i = j
            elif e in (10, 13):
                i += 1
                if e == 13 and i < len(buf) and buf[i] == 10:
                    i += 1
            else:
                out.append(e)
                i += 1
            continue
        if c == 0x28:
            depth += 1
            out.append(c)
        elif c == 0x29:
            depth -= 1
            if depth:
                out.append(c)
        else:
            out.append(c)
        i += 1
    return bytes(out), i

def _pdf_name_token(raw: bytes) -> bytes:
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
    return bytes(out)

def _pdf_tokens(buf: bytes):
    """A minimal PDF tokenizer for /XFA array entries (strings, names, ints, words)."""
    i, n = 0, len(buf)
    ws = b"\x00\t\n\x0c\r "
    delims = b"()<>[]{}/%"
    while i < n:
        c = buf[i]
        if c in ws:
            i += 1
            continue
        if c == 0x25:  # comment
            nl = buf.find(b"\n", i)
            i = n if nl < 0 else nl + 1
            continue
        if c == 0x28:  # literal string
            val, i = _pdf_literal_string(buf, i)
            yield ("string", val)
            continue
        if c == 0x3C and i + 1 < n and buf[i + 1] == 0x3C:
            yield ("dict", b"<<")
            i += 2
            continue
        if c == 0x3E and i + 1 < n and buf[i + 1] == 0x3E:
            yield ("dict", b">>")
            i += 2
            continue
        if c == 0x3C:  # hex string
            j = buf.find(b">", i + 1)
            if j < 0:
                j = n
            hexraw = re.sub(rb"\s+", b"", buf[i + 1:j])
            if len(hexraw) % 2:
                hexraw += b"0"
            try:
                val = bytes.fromhex(hexraw.decode("ascii", "ignore"))
            except ValueError:
                val = b""
            yield ("string", val)
            i = j + 1 if j < n else n
            continue
        if c == 0x2F:  # name
            j = i + 1
            while j < n and buf[j] not in ws and buf[j] not in delims:
                j += 1
            yield ("name", _pdf_name_token(buf[i + 1:j]))
            i = j
            continue
        if c in b"[]" or c in b"{}":
            yield ("punct", bytes([c]))
            i += 1
            continue
        if c in b"+-0123456789":
            j = i + 1
            while j < n and buf[j] in b"0123456789.":
                j += 1
            tok = buf[i:j]
            try:
                yield ("int", int(tok)) if b"." not in tok else ("num", tok)
            except ValueError:
                yield ("word", tok)
            i = j
            continue
        if (65 <= c <= 90) or (97 <= c <= 122):
            j = i + 1
            while j < n and (buf[j] not in ws) and (buf[j] not in delims):
                j += 1
            yield ("word", buf[i:j])
            i = j
            continue
        i += 1

def _pdf_xfa_array_pairs(array_buf: bytes):
    """Yield (packet_name_bytes, object_number, generation) from an /XFA array."""
    tokens = list(_pdf_tokens(array_buf))
    i = 0
    while i < len(tokens):
        kind, val = tokens[i]
        if kind in ("string", "name") and i + 3 < len(tokens):
            k1, n1 = tokens[i + 1]
            k2, n2 = tokens[i + 2]
            k3, w3 = tokens[i + 3]
            if k1 == "int" and k2 == "int" and k3 == "word" and w3 == b"R":
                yield val, n1, n2
                i += 4
                continue
        i += 1
