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

_XML_MISC = (r"<!--(?:[^-]|-(?!->))*-->|<\?(?:[^?]|\?(?!>))*\?>"
             r"|<!\[CDATA\[.*?\]\]>|<!DOCTYPE(?:[^>\[]|\[[^\]]*\])*>")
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
    Namespace declarations are resolved per element scope, so a nested
    rebinding of a prefix is never rewritten under the outer binding.
    """
    if not xml or "xmlns" not in xml:
        return xml
    targets = (("w", W_NS), ("mc", MC_NS))

    def _resolve_uri(name, scope, is_attr=False):
        if ":" in name:
            prefix = name.split(":", 1)[0]
            return scope.get(prefix)
        if is_attr:
            return None
        return scope.get("")

    def _usable(scope):
        out = {}
        for target, uri in targets:
            bound = scope.get(target)
            out[target] = bound is None or bound == uri
        return out

    def _canonical_attr_name(name, scope, usable):
        if ":" in name:
            prefix, local = name.split(":", 1)
            uri = scope.get(prefix)
            if uri == W_NS and usable["w"]:
                return "w:" + local
            if uri == MC_NS and usable["mc"]:
                return "mc:" + local
            return name
        return name

    def _canonical_value_token(token, scope, usable):
        if ":" in token:
            prefix, local = token.split(":", 1)
            uri = scope.get(prefix)
            if uri == W_NS and usable["w"]:
                return "w:" + local
            if uri == MC_NS and usable["mc"]:
                return "mc:" + local
            return token
        uri = scope.get(token)
        if uri == W_NS and usable["w"]:
            return "w"
        if uri == MC_NS and usable["mc"]:
            return "mc"
        return token

    def _prefixes_in_name(name):
        return {name.split(":", 1)[0]} if ":" in name else set()

    # Tokenize into a small tree so namespace binding scopes and subtree
    # residual-prefix usage can be computed before any declaration is dropped.
    tokens = []
    pos = 0
    for m in _CANON_TAG_RE.finditer(xml):
        if m.start() > pos:
            tokens.append(("raw", xml[pos:m.start()], None, None, None))
        if m.group(2) is None:
            tokens.append(("raw", m.group(0), None, None, None))
        else:
            closing = bool(m.group(1))
            attrs = m.group(3)
            self_closing = (not closing) and attrs.rstrip().endswith("/")
            tokens.append(("tag", closing, m.group(2), attrs, self_closing))
        pos = m.end()
    if pos < len(xml):
        tokens.append(("raw", xml[pos:], None, None, None))

    root = {"kind": "root", "children": []}
    stack = [root]
    for kind, a, b, c, d in tokens:
        if kind == "raw":
            stack[-1]["children"].append(
                {"kind": "raw", "text": a if b is None else a})
            # tuple layout for raw is (kind, text, ...)
            stack[-1]["children"][-1] = {"kind": "raw", "text": a}
            continue
        closing, name, attrs, self_closing = a, b, c, d
        if closing:
            if stack[-1].get("kind") == "elem" and stack[-1]["name"] == name:
                stack.pop()
            else:
                stack[-1]["children"].append(
                    {"kind": "raw", "text": f"</{name}>"})
            continue
        node = {"kind": "elem", "name": name, "attrs": attrs,
                "self_closing": self_closing, "children": []}
        stack[-1]["children"].append(node)
        if not self_closing:
            stack.append(node)

    def _parse_decls(attrs, scope):
        trimmed = (attrs or "").strip()
        if trimmed.endswith("/"):
            trimmed = trimmed[:-1]
        decls = []
        for name, value in _iter_attrs(trimmed):
            if name == "xmlns":
                prefix = ""
            elif name.startswith("xmlns:"):
                prefix = name[len("xmlns:"):]
            else:
                continue
            decls.append((prefix, value or ""))
        return decls

    def prepare(node, parent_scope):
        if node["kind"] == "raw":
            return
        if node["kind"] == "root":
            used, needs = set(), set()
            for child in node["children"]:
                prepare(child, parent_scope)
                if child["kind"] == "elem":
                    used.update(child.get("subtree_used", set()))
                    needs.update(child.get("subtree_needs", set()))
            node["subtree_used"] = used
            node["subtree_needs"] = needs
            return
        decls = _parse_decls(node["attrs"], parent_scope)
        scope = dict(parent_scope)
        for prefix, value in decls:
            if prefix == "" and value == "":
                scope.pop("", None)
            else:
                scope[prefix] = value
        node["scope"] = scope
        usable = _usable(scope)
        node["usable"] = usable
        # element name
        orig_name = node["name"]
        new_name = orig_name
        if ":" in orig_name:
            prefix, local = orig_name.split(":", 1)
            uri = scope.get(prefix)
            if uri == W_NS and usable["w"]:
                new_name = "w:" + local
            elif uri == MC_NS and usable["mc"]:
                new_name = "mc:" + local
        else:
            uri = scope.get("")
            if uri == W_NS and usable["w"]:
                new_name = "w:" + orig_name
            elif uri == MC_NS and usable["mc"]:
                new_name = "mc:" + orig_name
        node["new_name"] = new_name
        elem_uri = _resolve_uri(orig_name, scope, is_attr=False)
        own_used = set(_prefixes_in_name(new_name))
        own_needs = set()
        if ":" in new_name:
            new_pref = new_name.split(":", 1)[0]
            for target, uri in targets:
                if new_pref == target and usable[target]:
                    own_needs.add(target)
        trimmed = (node["attrs"] or "").strip()
        if trimmed.endswith("/"):
            trimmed = trimmed[:-1]
        items = []
        for name, value in _iter_attrs(trimmed):
            if name == "xmlns" or name.startswith("xmlns:"):
                items.append({"decl": True, "name": name, "value": value})
                continue
            newname = _canonical_attr_name(name, scope, usable)
            newvalue = value
            if (qualify_word_attrs and ":" not in name
                    and name in ("author", "initials", "date")
                    and elem_uri == W_NS and usable["w"]):
                newname = "w:" + name
            if (newname.startswith("mc:")
                    and newname.split(":", 1)[1] in _MC_QNAME_ATTRS
                    and value is not None):
                toks = [_canonical_value_token(tok, scope, usable)
                        for tok in str(value).split()]
                newvalue = " ".join(toks)
            if newname != name:
                own_needs.update(
                    (p for p in [newname.split(":", 1)[0]]
                     if p in ("w", "mc")))
            own_used.update(_prefixes_in_name(newname))
            if newname.startswith("mc:") and newvalue is not None:
                for tok in str(newvalue).split():
                    if ":" in tok:
                        own_used.add(tok.split(":", 1)[0])
                    elif tok in ("w", "mc"):
                        own_used.add(tok)
            if newname.startswith("mc:") and newvalue is not None:
                for tok in str(newvalue).split():
                    tok_prefix = tok.split(":", 1)[0]
                    if tok_prefix in ("w", "mc"):
                        own_needs.add(tok_prefix)
            items.append({"decl": False, "name": name, "newname": newname,
                          "value": value, "newvalue": newvalue})
        node["items"] = items
        node["own_used"] = own_used
        node["own_needs"] = own_needs
        used = set(own_used)
        needs = set(own_needs)
        for child in node["children"]:
            prepare(child, scope)
            if child["kind"] == "elem":
                used.update(child.get("subtree_used", set()))
                needs.update(child.get("subtree_needs", set()))
        node["subtree_used"] = used
        node["subtree_needs"] = needs

    prepare(root, {})
    changed = False

    def _attr_value(value):
        return str(value).replace('"', "&quot;")

    def emit(node, parent_scope, parent_out_scope):
        nonlocal changed
        if node["kind"] == "root":
            return "".join(emit(c, parent_scope, parent_out_scope)
                           for c in node["children"])
        if node["kind"] == "raw":
            return node["text"]
        scope = node["scope"]
        usable = node["usable"]
        out_items = []
        emitted_decls = []
        renamed_targets = set()
        for item in node["items"]:
            if item["decl"]:
                name = item["name"]
                value = item["value"]
                if name == "xmlns":
                    prefix = ""
                else:
                    prefix = name[len("xmlns:"):]
                uri_val = value or ""
                target = None
                for t, uri in targets:
                    if uri_val == uri:
                        target = (t, uri)
                        break
                keep = True
                if target is not None and prefix not in ("", target[0]):
                    t, uri = target
                    if usable.get(t) and prefix not in node["subtree_used"]:
                        # Alias no longer needed by any rewritten QName.
                        already = (scope.get(t) == uri) or (t in renamed_targets)
                        if already:
                            keep = False
                            changed = True
                        else:
                            name = "xmlns:" + t
                            renamed_targets.add(t)
                            changed = True
                    else:
                        keep = True
                if keep:
                    out_items.append((name, _attr_value(uri_val)))
                    decl_prefix = "" if name == "xmlns" else name[len("xmlns:"):]
                    emitted_decls.append((decl_prefix, uri_val))
            else:
                out_items.append((item["newname"],
                                  None if item["value"] is None
                                  else _attr_value(item["newvalue"])))
                if item["newname"] != item["name"] or item["newvalue"] != item["value"]:
                    changed = True
        out_scope = dict(parent_out_scope)
        for prefix, value in emitted_decls:
            if prefix == "" and value == "":
                out_scope.pop("", None)
            else:
                out_scope[prefix] = value
        for target, uri in targets:
            if target in node["own_needs"] and out_scope.get(target) != uri:
                if out_scope.get(target) not in (None, uri):
                    continue
                out_items.append(("xmlns:" + target, _attr_value(uri)))
                emitted_decls.append((target, uri))
                out_scope[target] = uri
                changed = True
        if node["new_name"] != node["name"]:
            changed = True
        attrs_text = " ".join(
            name if value is None else f'{name}="{value}"'
            for name, value in out_items)
        if attrs_text:
            attrs_text = " " + attrs_text
        if node["self_closing"]:
            opening = f"<{node['new_name']}{attrs_text} />"
            return opening
        inner = "".join(emit(c, scope, out_scope) for c in node["children"])
        return f"<{node['new_name']}{attrs_text}>{inner}</{node['new_name']}>"

    out = emit(root, {}, {})
    if not changed:
        return xml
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
