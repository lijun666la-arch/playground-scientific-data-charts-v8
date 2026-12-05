"""Run independently documented figure checks against an original-task checklist."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
from io import BytesIO

from PIL import Image, ImageCms

from mechanism_evidence import audit_mechanism
from verify_case import SVG, audit_chart_sources, in_output, read_json, verify_artifacts

CHECKS = ("charts", "style", "annotations", "provenance", "exports")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def normalized(text):
    return " ".join(text.split())


def svg_nodes(root, options):
    path = in_output(root, options["svg"])
    tree = ET.parse(path).getroot()
    require(tree.tag == SVG + "svg", f"{path.name}: not SVG")
    return path, {item.get("id"): item for item in tree.iter() if item.get("id")}


def figure_map(root, options, path):
    result = read_json(in_output(root, options["map"]))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    require(result["exports"]["svg"]["sha256"] == digest, "SVG and figure map belong to different versions")
    return result


def panel_map(mapping):
    return {p["svg_id"]: p for p in mapping["panels"]}


def charts(root, plan, options, expected):
    path, ids = svg_nodes(root, options)
    actual = figure_map(root, options, path)
    require(len(actual["panels"]) == len(expected["panels"]) > 0, "panel count differs")
    checks = []
    for requested, observed in zip(expected["panels"], actual["panels"]):
        key = observed["svg_id"]
        require(key in ids and requested["type"] == observed["type"] and
                requested["panel_label"] == observed["panel_label"], f"{key}: panel type/order/label differs")
        series = observed.get("series", [])
        counts = [len(s["rows"]) for s in series]
        require(counts == requested.get("rows_per_series", []), f"{key}: expected source row counts differ")
        for entry in series:
            for row in entry["rows"]:
                require(row["svg_id"] in ids and all(
                    isinstance(v, (float, int)) and float("-inf") < v < float("inf")
                    for v in row["plotted"].values()), f"{key}: missing or invalid mark")
        if "observation_marks" in requested:
            point_ids = [row["observation_svg_id"] for entry in series for row in entry["rows"]
                         if "observation_svg_id" in row]
            require(len(set(point_ids)) == len(point_ids) == requested["observation_marks"] and
                    set(point_ids) <= ids.keys(), f"{key}: raw observation marks differ")
        groups = [b for serie in series for b in serie.get("boxes", [])]
        counts_per_box = [box["n"] for box in groups]
        require(counts_per_box == requested.get("box_sample_counts", []), f"{key}: box sample counts differ")
        for box in groups:
            require(set(box["component_ids"]) <= ids.keys(), f"{key}: box component missing")
        for probe in requested.get("probes", []):
            row = series[probe["series"]]["rows"][probe["row"]]
            require(all(row["plotted"].get(k) == v for k, v in probe["plotted"].items()),
                    f"{key}: expected numeric probe differs")
            if "error_extent" in probe:
                require(row.get("error_extent") == probe["error_extent"], f"{key}: error endpoints differ")
        clipped = observed.get("data_audit", {}).get("clipped_marks", [])
        require(not clipped or requested.get("permit_clipping"), f"{key}: unintended clipping")
        checks.append({"panel": key, "rows_per_series": counts, "box_sample_counts": counts_per_box,
                       "clipped_marks": clipped, "numeric_probes": len(requested.get("probes", []))})
    return {"panels": checks}


def style(root, plan, options, expected):
    path, ids = svg_nodes(root, options)
    if "map" not in options:
        require(expected.get("svg_attributes"), "direct SVG checks require svg_attributes probes")
        for probe in expected["svg_attributes"]:
            node = ids[probe["svg_id"]]
            for key, value in probe["attributes"].items():
                require(node.get(key) == value, f"{probe['svg_id']}: exported {key} differs")
        return {"svg_attributes_checked": len(expected["svg_attributes"])}
    actual = figure_map(root, options, path)
    applied = actual["style"]
    profile = (plan.parent / expected["profile"]).resolve()
    require(hashlib.sha256(profile.read_bytes()).hexdigest() == applied.get("profile_sha256"),
            "applied style profile hash differs")
    require(expected.get("properties"), "indicate the style properties required by the task")
    for key, value in expected["properties"].items():
        require(applied.get(key) == value, f"applied style differs for {key}")
    panels = panel_map(actual)
    if expected.get("font_family"):
        require(actual["fonts"][0]["family"] == expected["font_family"], "unexpected primary font")
    for panel, colors in expected.get("series_colors", {}).items():
        series = panels[panel]["series"]
        require([s["color"] for s in series] == colors, f"{panel}: artist colors differ")
        for entry, color in zip(series, colors):
            marks = {row["svg_id"] for row in entry["rows"]}
            require(all(any(color in str(child.attrib).lower() for child in ids[mark].iter())
                        for mark in marks), f"{panel}: delivered SVG does not contain expected series color {color}")
    for probe in expected.get("text_sizes", []):
        elements = [n for n in ids[probe["panel"]].iter(SVG + "text")
                    if normalized("".join(n.itertext())) == normalized(probe["text"])]
        require(elements and all(any(float(size) == probe["size_pt"] for size in
                                      re.findall(r"font-size:\s*([\d.]+)px", n.get("style", "")))
                                 for n in elements), f"delivered font size differs for {probe['text']!r}")
    for probe in expected.get("strokes", []):
        widths = [float(width) for n in ids[probe["svg_id"]].iter()
                  for width in re.findall(r"stroke-width:\s*([\d.]+)", n.get("style", ""))]
        require(probe["width_pt"] in widths, f"delivered stroke width differs for {probe['svg_id']}")
    for panel, location in expected.get("legend_locations", {}).items():
        require(panels[panel]["legend_loc"] == location, f"{panel}: legend location differs")
    require(actual["layout_verified_on_agg"] and not actual["warnings"], "figure renderer reported a layout/font warning")
    return {"profile_sha256": applied["profile_sha256"], "properties": expected["properties"],
            "layout_verified_on_agg": True}


def visible_text(node):
    return [normalized("".join(element.itertext())) for element in node.iter(SVG + "text")
            if element.get("display") != "none" and element.get("visibility") != "hidden"]


def check_context_labels(root, expected, ids):
    """Match source-derived context labels against scoped SVG text and delivered PDFs."""
    entries = expected["context_labels"]
    require(isinstance(entries, list) and entries, "list the required context labels")
    pdf_texts = {}
    results = []
    for entry in entries:
        key, locator = entry["svg_id"], entry["source"]
        phrases = entry["phrases"]
        require(normalized(locator) and isinstance(phrases, list) and phrases
                and all(normalized(phrase) for phrase in phrases),
                f"{key}: context labels need nonempty phrases and evidence locator")
        require(key in ids, f"{key}: missing context label object")
        text = " ".join(visible_text(ids[key]))
        for phrase in phrases:
            require(normalized(phrase) in text, f"{key}: SVG context phrase missing: {phrase!r}")
        checked_pdfs = []
        for preview in entry.get("pdf_previews", []):
            path = in_output(root, preview["path"])
            page = preview["page"]
            require(path.suffix.lower() == ".pdf" and type(page) is int and page >= 1,
                    f"{key}: context PDF check needs a 1-based page number")
            cache_key = (path, page)
            if cache_key not in pdf_texts:
                import pymupdf
                with pymupdf.open(path) as document:
                    require(page <= len(document), f"{path.name}: missing page {page}")
                    pdf_texts[cache_key] = normalized(document[page - 1].get_text())
            for phrase in phrases:
                require(normalized(phrase) in pdf_texts[cache_key],
                        f"{path.name} page {page}: context phrase missing: {phrase!r}")
            checked_pdfs.append({"path": preview["path"], "page": page})
        results.append({"svg_id": key, "source": locator, "phrases": phrases, "pdf_previews": checked_pdfs})
    return results


def annotations(root, plan, options, expected):
    path, ids = svg_nodes(root, options)
    mapping = panel_map(figure_map(root, options, path)) if "map" in options else {}
    results = []
    require(expected["panels"], "specify required annotation texts")
    for request in expected["panels"]:
        node_id = request.get("svg_id")
        node = ids[node_id] if node_id else ET.parse(path).getroot()
        text = visible_text(node)
        actual = mapping.get(node_id, {})
        labels = request.get("labels", {})
        required_text = request.get("required_text", [])
        require(labels or required_text or request.get("claims"), f"{node_id}: list required labels, text or claims")
        caption = visible_text(ids["figure-caption"]) if "figure-caption" in ids else []
        scoped_notes = [line for line in actual.get("caption_lines", []) if normalized(line) in caption]
        for key, value in labels.items():
            on_figure = normalized(value) in text
            if key == "error_label":
                marker = actual.get("panel_label")
                entry = f"{marker}. {value}" if marker else value
                on_figure |= entry in scoped_notes
            require(on_figure, f"{node_id}: missing rendered {key} {value!r}")
            if key in ("xlabel", "ylabel", "error_label") and actual:
                require(actual.get(key) == value, f"{node_id}: wrong semantic slot for {key}")
        for label in required_text:
            require(normalized(label) in text or label in scoped_notes, f"{node_id}: missing visible text {label!r}")
        if "legend" in request:
            legend = request["legend"]
            require(actual.get("legend_labels") == legend and all(normalized(x) in text for x in legend),
                    f"{node_id}: legend order or series labels differ")
        for key, value in request.get("axis", {}).items():
            observed = actual.get("data_audit", {}).get(key, actual.get(key))
            require(observed == value, f"{node_id}: axis requirement differs for {key}")
        for claim in request.get("claims", []):
            label, kind = claim["label"], claim["kind"]
            require(kind in ("significance", "sample_size", "other") and normalized(label) in text,
                    f"{node_id}: missing or unsupported annotation {label!r}")
            if actual:
                match = next((mark for mark in actual["annotations"] if mark["label"] == label
                              and mark.get("kind") == kind and mark.get("source") == claim["source"]), None)
                require(match is not None and match["svg_id"] in ids and
                        normalized(label) in visible_text(ids[match["svg_id"]]),
                        f"{node_id}: annotation source/mapping differs")
                if kind == "sample_size" and "box_index" in claim:
                    boxes = [box for series in actual["series"] for box in series.get("boxes", [])]
                    count = boxes[claim["box_index"]]["n"]
                    require(count == claim["value"] and re.search(rf"\bn\s*=\s*{count}\b", label),
                            f"{node_id}: sample size differs from raw group count")
            else:
                require(claim.get("source"), f"{node_id}: evidence locator is required")
        results.append({"svg_id": node_id, "text_checks": len(labels) + len(required_text), "claims": len(request.get("claims", []))})
    findings = {"panels": results}
    if "context_labels" in expected:
        findings["context_labels"] = check_context_labels(root, expected, ids)
    return findings


def provenance(root, plan, options, expected):
    path, ids = svg_nodes(root, options)
    details = {}
    mapping = None
    if "map" in options:
        mapping = read_json(in_output(root, options["map"]))
        details = audit_chart_sources(root, {"source_map": options["map"], "drawing_spec": options["spec"]}, path)
        require(all(details.get(key) == value for key, value in expected.get("counts", {}).items()),
                "unexpected number of mapped rows or nodes/relations")
        if "reverse_probes" in expected:
            rows = [(s["source"], row) for p in mapping["panels"] for s in p.get("series", []) for row in s["rows"]]
            for probe in expected["reverse_probes"]:
                found = {row["svg_id"] for source, row in rows if source["file"] == probe["file"]
                         and source.get("sheet") == probe.get("sheet") and probe["cell"] in row["cells"].values()}
                require(found == set(probe["svg_ids"]), f"reverse lookup differs for {probe['cell']}")
            details["reverse_probes"] = len(expected["reverse_probes"])
    if "ledger" in expected:
        entries = read_json((plan.parent / expected["ledger"]).resolve())
        required_ids = set(expected["key_elements"])
        require(required_ids and required_ids <= {entry["svg_id"] for entry in entries},
                "evidence ledger misses required figure elements")
        for entry in entries:
            source = (plan.parent / entry["file"]).resolve()
            require(entry["svg_id"] in ids and str(entry.get("locator", "")).strip() and
                    str(entry.get("version", "")).strip(), "evidence needs a valid SVG ID, version and source locator")
            require(hashlib.sha256(source.read_bytes()).hexdigest() == entry["sha256"],
                    f"source hash differs for {entry['svg_id']}")
        details["ledger_entries"] = len(entries)
        if "mechanism_relations" in expected:
            details["mechanism"] = audit_mechanism(ids, entries, expected["mechanism_relations"], mapping)
    elif "mechanism_relations" in expected:
        raise ValueError("mechanism evidence requires a source ledger")
    require(details, "provide a figure map and specification or an element evidence ledger")
    return details


def exports(root, plan, options, expected):
    manifest = read_json((plan.parent / expected["manifest"]).resolve())
    checked = verify_artifacts(root, manifest)
    formats = Counter(Path(item["path"]).suffix.lower().lstrip(".") for item in checked)
    require(set(expected["required_formats"]) <= formats.keys(), "mandatory output formats are missing")
    for item in manifest:
        path = in_output(root, item["path"])
        if path.suffix.lower() == ".png" and item.get("icc_profile_required"):
            result = next(record for record in checked if item["path"] == record["path"])
            require(result["icc_profile"], f"{path.name}: ICC profile missing")
        if path.suffix.lower() == ".png" and "icc_profile_name" in item:
            with Image.open(path) as png:
                data = png.info.get("icc_profile")
            require(data, f"{path.name}: ICC profile missing")
            name = ImageCms.getProfileName(ImageCms.ImageCmsProfile(BytesIO(data))).strip()
            require(item["icc_profile_name"].casefold() in name.casefold(),
                    f"{path.name}: unexpected ICC profile {name}")
            next(record for record in checked if record["path"] == item["path"])["icc_profile_name"] = name
        if path.suffix.lower() == ".pdf" and item.get("embedded_fonts"):
            import pymupdf
            with pymupdf.open(path) as pdf:
                fonts = {font[0] for page in pdf for font in page.get_fonts()}
                require(fonts and all(xref > 0 and pdf.extract_font(xref)[-1] for xref in fonts),
                        f"{path.name}: PDF has no fonts or uses unembedded fonts")
                next(record for record in checked if record["path"] == item["path"])["embedded_font_count"] = len(fonts)
        if path.suffix.lower() == ".pptx" and item.get("editable_objects"):
            with ZipFile(path) as pptx:
                slide_files = [x for x in pptx.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)]
                objects = ("}sp", "}cxnSp", "}graphicFrame")
                for slide in slide_files:
                    require(any(node.tag.endswith(objects) for node in ET.fromstring(pptx.read(slide)).iter()),
                            f"{path.name}: {slide} has no editable shapes/charts/tables")
                require(slide_files, f"{path.name}: no slides")
    return {"formats": dict(formats), "artifacts": checked}


def run_checks(root, plan_path, plan, selected=CHECKS):
    impl = dict(zip(CHECKS, (charts, style, annotations, provenance, exports)))
    result = {}
    for check in selected:
        try:
            expected = plan["checks"][check]
            if expected.get("not_applicable_reason"):
                require(str(expected["not_applicable_reason"]).strip() and check != "exports",
                        "export checks are mandatory")
                result[check] = {"status": "not_applicable", "reason": expected["not_applicable_reason"]}
            else:
                findings = impl[check](root, plan_path, plan, expected)
                result[check] = {"status": "pass", "findings": findings}
        except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError, ET.ParseError, BadZipFile) as exc:
            result[check] = {"status": "fail", "reason": str(exc)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=(*CHECKS, "all"))
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    plan_path = args.plan.resolve()
    plan = read_json(plan_path)
    root = args.output.resolve()
    selected = CHECKS if args.check == "all" else [args.check]
    result = run_checks(root, plan_path, plan, selected)
    protected = {plan_path}
    protected.update((root / plan[key]).resolve() for key in ("svg", "map", "spec") if key in plan)
    require(args.report.resolve() not in protected, "report would overwrite a check input")
    args.report.write_text(json.dumps({"case_id": plan.get("case_id"), "checks": result},
                                      indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(" ".join(f"{name}={row['status']}" for name, row in result.items()))
    return int(any(row["status"] == "fail" for row in result.values()))


if __name__ == "__main__":
    sys.exit(main())
