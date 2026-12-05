"""Apply checked attribute or plain-text SVG edits, preserving the XML tree."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from xml.dom import Node, minidom


def text_segments(element, preserve=False):
    """Return editable text runs in SVG text/tspan content in document order."""
    if element.localName not in {"text", "tspan"}:
        raise ValueError("text_segments requires an SVG text or tspan element")
    space = element.getAttributeNS("http://www.w3.org/XML/1998/namespace", "space")
    if space:
        preserve = space == "preserve"
    for node in element.childNodes:
        if node.nodeType == Node.TEXT_NODE:
            if preserve or node.data.strip() or "\n" not in node.data:
                yield node
        elif node.nodeType == Node.ELEMENT_NODE:
            if node.localName != "tspan":
                raise ValueError(f"unsupported text child {node.localName}; target its individual SVG object")
            yield from text_segments(node, preserve)



def apply_edits(svg, changes):
    scan = svg.decode("utf-8-sig")
    if "\0" in scan or re.search(r"<!ENTITY", scan, flags=re.IGNORECASE):
        raise ValueError("SVG must be UTF-8 XML without entity declarations")
    dtd = re.search(r"<!DOCTYPE\b[^>]*>", scan, flags=re.IGNORECASE)
    if dtd and not re.fullmatch(
        r'<!DOCTYPE\s+svg\s+PUBLIC\s+"-//W3C//DTD SVG 1\.[01]//EN"\s+"http://www.w3.org/Graphics/SVG/1\.[01]/DTD/svg1[01].dtd"\s*>',
        dtd[0],
    ):
        raise ValueError("unsupported SVG DOCTYPE")
    doc = minidom.parseString(svg)
    if doc.documentElement.localName != "svg":
        raise ValueError("input root is not SVG")
    original = doc.toxml()
    indexed = {}
    for element in doc.getElementsByTagName("*"):
        if element.hasAttribute("id"):
            key = element.getAttribute("id")
            if key in indexed:
                raise ValueError(f"duplicate SVG ID: {key}")
            indexed[key] = element
    if not isinstance(changes, list) or not changes:
        raise ValueError("changes must be a nonempty array")
    seen = set()
    undo = []
    for change in changes:
        key, name = change["id"], change["attribute"]
        before, after = change["before"], change["after"]
        if (key, name) in seen or key not in indexed:
            raise ValueError(f"unknown ID or repeated edit: {key}/{name}")
        if not change["source"] or before == after:
            raise ValueError(f"edit needs a source and a distinct replacement: {key}/{name}")
        if name != "text_segments" and (not isinstance(after, str) or not isinstance(before, str)):
            raise ValueError(f"{key}/{name} requires string values")
        element = indexed[key]
        if name == "text_segments":
            nodes = list(text_segments(element))
            if (not isinstance(before, list) or not isinstance(after, list) or
                    len(nodes) != len(after) or any(not isinstance(text, str) for text in after)):
                raise ValueError(f"{key} requires the same number of text segments before and after")
            if [node.data for node in nodes] != before:
                raise ValueError(f"old text segments differ for {key}")
            for node, value in zip(nodes, after):
                node.data = value
            undo.extend(lambda node=node, value=value: setattr(node, "data", value)
                        for node, value in zip(nodes, before))
        elif name == "text":
            if len(element.childNodes) != 1 or element.firstChild.nodeType != Node.TEXT_NODE:
                raise ValueError(f"{key} is not a single plain-text node")
            node = element.firstChild
            if node.data != before:
                raise ValueError(f"old text differs for {key}")
            node.data = after
            undo.append(lambda node=node, value=before: setattr(node, "data", value))
        else:
            if not re.fullmatch(r"[A-Za-z_][\w.-]*", name) or name.lower().startswith(("on", "xmlns")) or name in {"id", "href"}:
                raise ValueError(f"unsupported attribute: {name}")
            if element.getAttributeNode(name) is None or element.getAttribute(name) != before:
                raise ValueError(f"old attribute differs for {key}/{name}")
            element.setAttribute(name, after)
            undo.append(lambda element=element, name=name, value=before: element.setAttribute(name, value))
        seen.add((key, name))
    result = doc.toxml(encoding="utf-8")
    for revert in reversed(undo):
        revert()
    if doc.toxml() != original:
        raise ValueError("changes outside requested SVG properties")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("input", "changes", "output", "record"):
        parser.add_argument(arg, type=Path)
    paths = parser.parse_args()
    if len({p.resolve() for p in (paths.input, paths.changes, paths.output, paths.record)}) != 4:
        parser.error("input, changes, output and record need separate paths")
    original = paths.input.read_bytes()
    changes = json.loads(paths.changes.read_text(encoding="utf-8"))
    updated = apply_edits(original, changes)
    paths.output.write_bytes(updated)
    record = {
        "input": str(paths.input), "output": str(paths.output), "changes": changes,
        "input_sha256": hashlib.sha256(original).hexdigest(),
        "output_sha256": hashlib.sha256(updated).hexdigest(),
        "unchanged_outside_selected_properties": True,
    }
    paths.record.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"SVG edit failed: {exc}")
