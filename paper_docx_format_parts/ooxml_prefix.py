# -*- coding: utf-8 -*-
"""Token-aware OOXML namespace-prefix canonicalization.

One shared implementation for the formatter, the pipeline and the review
corpus converter (F12/F13/F14/F47).  Namespace prefixes are rewritten only in
element/attribute QNames, never in text nodes or attribute values; default
namespace declarations are scoped per element; QName-valued mc:* attributes
are updated so no dangling prefix remains.
"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape as _esc

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"

_XML_MISC = r"<!--(?:[^-]|-(?!->))*-->|<\?(?:[^?]|\?(?!>))*\?>"
_XML_ATTRIBUTES = r"""(?:[^>"']|"[^"]*"|'[^']*')*"""
_CANON_TAG_RE = re.compile(
    rf"{_XML_MISC}|<(/?)([A-Za-z_][\w.\-]*(?::[A-Za-z_][\w.\-]*)?)({_XML_ATTRIBUTES})>",
    re.S)
_MC_QNAME_ATTRS = {"Ignorable", "MustUnderstand", "ProcessContent",
                   "PreserveElements", "PreserveAttributes", "Requires"}


def _iter_attrs(attrs: str):
    """Yield (name, value) for one tag's attribute text."""
    i, n = 0, len(attrs or "")
    while i < n:
        while i < n and attrs[i].isspace():
            i += 1
        if i >= n or attrs[i] == "/":
            break
        start = i
        while i < n and attrs[i] not in " \t\r\n=/>":
            i += 1
        name = attrs[start:i]
        if not name:
            i += 1
            continue
        while i < n and attrs[i].isspace():
            i += 1
        value = None
        if i < n and attrs[i] == "=":
            i += 1
            while i < n and attrs[i].isspace():
                i += 1
            if i < n and attrs[i] in "\"'":
                quote = attrs[i]
                i += 1
                vstart = i
                while i < n and attrs[i] != quote:
                    i += 1
                value = attrs[vstart:i]
                if i < n:
                    i += 1
            else:
                vstart = i
                while i < n and attrs[i] not in " \t\r\n/":
                    i += 1
                value = attrs[vstart:i]
        yield name, value


def _ooxml_ns_bindings(xml: str) -> dict:
    bindings = {}
    for m in _CANON_TAG_RE.finditer(xml):
        if m.group(2) is None:
            continue
        for name, value in _iter_attrs(m.group(3)):
            if name == "xmlns":
                prefix = ""
            elif name.startswith("xmlns:"):
                prefix = name[len("xmlns:"):]
            else:
                continue
            bindings.setdefault(prefix, value or "")
    return bindings


def _canonical_name(name: str, renames: dict) -> str:
    if ":" in name:
        prefix, local = name.split(":", 1)
        return f"{renames.get(prefix, prefix)}:{local}"
    target = renames.get("")
    return f"{target}:{name}" if target else name


def _rename_qname_list(value: str, renames: dict) -> str:
    out = []
    for token in str(value or "").split():
        if ":" in token:
            prefix, local = token.split(":", 1)
            out.append(f"{renames.get(prefix, prefix)}:{local}")
        else:
            out.append(renames.get(token, token))
    return " ".join(out)


def canonicalize_ooxml_prefixes(xml: str, *, qualify_word_attrs: bool = False) -> str:
    """Spell the WordprocessingML/markup-compatibility namespaces as `w:`/`mc:`.

    Only prefix bindings to those two namespaces are touched; text nodes and
    attribute values are preserved byte-for-byte except value quote escaping
    required by the re-emitted attribute.  When `qualify_word_attrs` is true,
    unqualified `author`/`initials`/`date` ATTRIBUTES on Word elements are
    rewritten to `w:` attributes (inside start tags only, never prose).
    """
    if not xml or "xmlns" not in xml:
        return xml
    bindings = _ooxml_ns_bindings(xml)
    if not bindings:
        return xml
    renames, rename_decls, drop_decls, add_decls = {}, {}, set(), {}
    for target, uri in (("w", W_NS), ("mc", MC_NS)):
        current = bindings.get(target)
        if current is not None and current != uri:
            continue
        canonical_is = current == uri
        default_is = bindings.get("") == uri
        aliases = [p for p, u in bindings.items()
                   if u == uri and p not in ("", target)]
        if default_is:
            renames[""] = target
        if canonical_is:
            for prefix in aliases:
                drop_decls.add(prefix)
                renames[prefix] = target
        elif aliases:
            first = aliases[0]
            rename_decls[first] = target
            renames[first] = target
            for prefix in aliases[1:]:
                drop_decls.add(prefix)
                renames[prefix] = target
        elif default_is:
            add_decls[target] = uri
    if not renames and not drop_decls and not qualify_word_attrs:
        return xml

    qualified_any = False

    def attr_value(value):
        return str(value).replace('"', "&quot;")

    def rewrite_attrs(attrs, word_element=False):
        nonlocal qualified_any
        trimmed = attrs.strip()
        self_closing = trimmed.endswith("/")
        body = trimmed[:-1] if self_closing else trimmed
        parts = []
        for name, value in _iter_attrs(body):
            if name == "xmlns":
                parts.append(f'xmlns="{attr_value(value)}"')
                continue
            if name.startswith("xmlns:"):
                alias = name[len("xmlns:"):]
                if alias in drop_decls:
                    continue
                if alias in rename_decls:
                    parts.append(f'xmlns:{rename_decls[alias]}="{attr_value(value)}"')
                else:
                    parts.append(f'{name}="{attr_value(value)}"')
                continue
            if (qualify_word_attrs and word_element and ":" not in name
                    and name in ("author", "initials", "date")):
                target = "w:" + name
                qualified_any = True
            else:
                target = _canonical_name(
                    name, {p: t for p, t in renames.items() if p})
            if target.startswith("mc:") and target.split(":", 1)[1] in _MC_QNAME_ATTRS:
                value = _rename_qname_list(value, renames)
            if value is None:
                parts.append(target)
            else:
                parts.append(f'{target}="{attr_value(value)}"')
        out = (" " + " ".join(parts)) if parts else ""
        if self_closing:
            out += " /"
        return out

    default_stack = [None]
    word_prefix_stack = [None]
    canonical_for_default = {"w": W_NS, "mc": MC_NS}

    def _scoped_default_name(name, default_uri):
        if ":" in name:
            return _canonical_name(name, renames)
        target = next((p for p, u in canonical_for_default.items()
                       if u == default_uri and renames.get("") == p), None)
        if target:
            return f"{target}:{name}"
        return name

    def _default_decl(attrs):
        for _n, _v in _iter_attrs(attrs):
            if _n == "xmlns":
                return _v or ""
        return None

    def _prefixed_decl(attrs, prefix):
        want = "xmlns:" + prefix
        for _n, _v in _iter_attrs(attrs):
            if _n == want:
                return _v or ""
        return None

    def canon_tag(m):
        if m.group(2) is None:
            return m.group(0)
        closing, name, attrs = m.group(1), m.group(2), m.group(3)
        self_closing = (not closing) and attrs.rstrip().endswith("/")
        if closing:
            new_name = _scoped_default_name(name, default_stack[-1])
            word_uri = word_prefix_stack[-1]
            if len(default_stack) > 1:
                default_stack.pop()
            if len(word_prefix_stack) > 1:
                word_prefix_stack.pop()
        else:
            decl = _default_decl(attrs)
            uri = decl if decl is not None else default_stack[-1]
            w_decl = _prefixed_decl(attrs, "w")
            word_uri = w_decl if w_decl is not None else word_prefix_stack[-1]
            new_name = _scoped_default_name(name, uri)
            if not self_closing:
                default_stack.append(uri)
                word_prefix_stack.append(word_uri)
        if word_uri is None and ("w" in renames.values()
                                or add_decls.get("w") == W_NS):
            word_uri = W_NS
        word_element = new_name.startswith("w:") and word_uri == W_NS
        new_attrs = rewrite_attrs(attrs, word_element)
        return f"<{closing}{new_name}{new_attrs}>"

    out = _CANON_TAG_RE.sub(canon_tag, xml)
    if not renames and not drop_decls and not qualified_any:
        return xml
    needed = dict(add_decls)
    for prefix, target in renames.items():
        if prefix != target:
            needed.setdefault(target, W_NS if target == "w" else MC_NS)
    root = _root_ns_declarations(out)
    missing = {p: u for p, u in needed.items() if root.get(p) != u}
    if missing:
        insert = "".join(f' xmlns:{p}="{_esc(u)}"' for p, u in sorted(missing.items()))
        for m in _CANON_TAG_RE.finditer(out):
            if m.group(2) is None or m.group(1):
                continue
            out = (f"{out[:m.start()]}<{m.group(2)}{insert}{m.group(3)}>"
                   f"{out[m.end():]}")
            break
    return out


def _root_ns_declarations(xml: str) -> dict:
    for m in _CANON_TAG_RE.finditer(xml or ""):
        if m.group(2) is None or m.group(1):
            continue
        decls = {}
        for name, value in _iter_attrs(m.group(3)):
            if name == "xmlns":
                decls[""] = value or ""
            elif name.startswith("xmlns:"):
                decls[name[len("xmlns:"):]] = value or ""
        return decls
    return {}
