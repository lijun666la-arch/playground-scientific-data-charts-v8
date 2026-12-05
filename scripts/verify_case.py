"""Verify a result.json against the case contract and inspect its actual artifacts."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET

from source_table import table
from svg_geometry import GeometryAudit

from PIL import Image
from matplotlib.cbook import boxplot_stats

SVG = "{http://www.w3.org/2000/svg}"
SCHEMA_KEYS = {"$schema", "$ref", "properties", "required", "allOf", "oneOf", "anyOf"}
TYPE_MAP = {"string": str, "object": dict, "array": list, "boolean": bool,
            "integer": int, "number": (int, float), "null": type(None)}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def is_schema(value):
    return isinstance(value, dict) and (
        bool(SCHEMA_KEYS & value.keys()) or isinstance(value.get("type"), (str, list))
    )


def schema_check(schema, result):
    import jsonschema
    from referencing import Registry

    validator = jsonschema.validators.validator_for(schema)
    validator.check_schema(schema)
    # Local references are allowed. Do not resolve remote schemas from case inputs.
    errors = sorted(validator(schema, registry=Registry()).iter_errors(result), key=lambda e: e.json_path)
    if errors:
        raise ValueError("result schema violations: " + " | ".join(
            f"{err.json_path}: {err.message}" for err in errors[:8]))


def verify_contract(case, result, reviewed_schema=None):
    if not isinstance(case, dict) or not isinstance(result, dict):
        raise ValueError("case and result must be JSON objects")
    if "case_id" not in case or "case_id" not in result or result["case_id"] != case["case_id"]:
        raise ValueError("result.case_id must match case.case_id")
    raw = case.get("output_contract")
    if reviewed_schema is not None:
        schema_check(reviewed_schema, result)
    if is_schema(raw):
        schema_check(raw, result)
        return "native JSON Schema" + (" and reviewed schema" if reviewed_schema is not None else "")
    if isinstance(raw, dict) and raw:
        fields = raw
    elif isinstance(raw, list) and raw and all(isinstance(entry, str) for entry in raw):
        fields = dict.fromkeys(raw)
    elif reviewed_schema is not None:
        return "reviewed schema"
    else:
        raise ValueError("normalize this case contract to a reviewed JSON Schema via --schema")
    for field, rule in fields.items():
        if isinstance(rule, dict) and rule.get("required") is False:
            continue
        if field not in result:
            raise ValueError(f"result missing output_contract field: {field}")
        declared = rule.get("type") if isinstance(rule, dict) else rule
        kind = TYPE_MAP.get(declared) if isinstance(declared, str) else None
        if kind and (not isinstance(result[field], kind) or
                     (declared in {"integer", "number"} and isinstance(result[field], bool))):
            raise ValueError(f"result field {field} must be {declared}")
    return "case field list/map" + (" and reviewed schema" if reviewed_schema is not None else "")


def in_output(root, value):
    candidate = root / value
    path = candidate.resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"missing, empty or out-of-directory artifact: {value}")
    if candidate.is_symlink() or Path(value).is_absolute():
        raise ValueError(f"artifact must be a relative regular file: {value}")
    return path


def svg_properties(path, item):
    root = ET.parse(path).getroot()
    if root.tag != SVG + "svg":
        raise ValueError(f"{path.name} is not SVG")
    ids = [node.attrib["id"] for node in root.iter() if "id" in node.attrib]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name}: duplicate IDs")
    id_set = set(ids)
    missing_refs = set()
    for node in root.iter():
        for name, value in node.attrib.items():
            targets = re.findall(r"url\(\s*#([^\s)]+)\s*\)", value)
            if name.rsplit("}", 1)[-1] == "href" and value.startswith("#"):
                targets.append(value[1:])
            missing_refs.update(set(targets) - id_set)
    if missing_refs:
        raise ValueError(f"{path.name}: unresolved internal SVG references: {sorted(missing_refs)[:8]}")
    text = [x for x in root.iter(SVG + "text") if "".join(x.itertext()).strip()]
    if item.get("editable_text") and not text:
        raise ValueError(f"{path.name}: required editable SVG text missing")
    if set(item.get("required_ids", [])) - id_set:
        raise ValueError(f"{path.name}: declared SVG IDs missing")
    return {"viewBox": root.get("viewBox"), "width": root.get("width"), "height": root.get("height"),
            "editable_text_nodes": len(text), "id_count": len(ids)}


def png_properties(path, item):
    with Image.open(path) as png:
        if png.format != "PNG":
            raise ValueError(f"{path.name} is not a PNG")
        png.load()
        dpi = png.info.get("dpi")
        size = list(png.size)
        if "pixels" in item and item["pixels"] != size:
            raise ValueError(f"{path.name}: expected {item['pixels']} pixels, got {size}")
        if "dpi" in item and (not dpi or any(abs(v - item["dpi"]) > .1 for v in dpi)):
            raise ValueError(f"{path.name}: PNG DPI differs from {item['dpi']}")
        alpha = png.convert("RGBA").getchannel("A").getextrema()
        transparent = alpha[0] < 255
        if "transparent" in item and item["transparent"] != transparent:
            raise ValueError(f"{path.name}: unexpected alpha coverage")
        if "color_mode" in item and item["color_mode"] != png.mode:
            raise ValueError(f"{path.name}: unexpected color mode {png.mode}")
        return {"pixels": size, "dpi": dpi, "color_mode": png.mode, "transparency_used": transparent,
                "icc_profile": bool(png.info.get("icc_profile"))}


def pdf_properties(path, item):
    try:
        import pymupdf
    except ImportError:
        return pdf_via_poppler(path, item)
    with pymupdf.open(path) as document:
        if not document.is_pdf or not document.page_count:
            raise ValueError(f"{path.name}: PDF is empty or invalid")
        page = document[0]
        size = [page.rect.width, page.rect.height]
        drawings = len(page.get_drawings())
        has_text = bool(page.get_text().strip())
        if item.get("vector") and not (drawings or has_text):
            raise ValueError(f"{path.name}: first page has no drawing objects or editable text")
        page.get_pixmap(dpi=48)
        validate_pdf_shape(path, item, document.page_count, size)
        return {"pages": document.page_count, "first_page_points": size, "drawings_on_first_page": drawings,
                "fonts_on_first_page": sorted({record[3] for record in page.get_fonts()}), "rendered": True}


def validate_pdf_shape(path, item, page_count, size):
    if "pages" in item and item["pages"] != page_count:
        raise ValueError(f"{path.name}: unexpected PDF page count {page_count}")
    if "points" in item and (len(item["points"]) != 2 or any(
        not math.isclose(a, b, abs_tol=.5) for a, b in zip(item["points"], size)
    )):
        raise ValueError(f"{path.name}: unexpected PDF page dimensions {size}")


def pdf_via_poppler(path, item):
    if not (shutil.which("pdfinfo") and shutil.which("pdftoppm")):
        raise ValueError("PDF verification requires PyMuPDF or Poppler tools")
    info = subprocess.run(["pdfinfo", str(path)], check=True, capture_output=True, text=True).stdout
    pages = re.search(r"^Pages:\s+(\d+)", info, re.M)
    size = re.search(r"^Page size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts", info, re.M)
    if not pages or not size:
        raise ValueError(f"{path.name}: could not parse PDF page dimensions")
    count, points = int(pages[1]), [float(size[1]), float(size[2])]
    validate_pdf_shape(path, item, count, points)
    subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "48", "-png", str(path)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if item.get("vector"):
        raise ValueError("verify vector drawing operators with PyMuPDF or an equivalent independent review")
    return {"pages": count, "first_page_points": points, "rendered": True}


def audit_chart_sources(root, item, svg_path):
    """Re-read selected input rows and independently compare the delivered map."""
    if "source_map" not in item:
        return {}
    map_path = in_output(root, item["source_map"])
    spec_path = in_output(root, item["drawing_spec"])
    mapping, spec = read_json(map_path), read_json(spec_path)
    if mapping.get("spec_sha256") != hashlib.sha256(spec_path.read_bytes()).hexdigest():
        raise ValueError(f"{map_path.name}: specification hash differs")
    root_svg = ET.parse(svg_path).getroot()
    svg_ids = {node.get("id") for node in root_svg.iter()}
    figures = mapping["panels"]
    if len(figures) != len(spec["panels"]):
        raise ValueError(f"{map_path.name}: unexpected panel count")
    rows_checked = relations_checked = geometry_checked = 0
    geometry_out_of_scope = []
    for panel, drawn in zip(spec["panels"], figures):
        if panel["type"] != drawn["type"] or drawn["svg_id"] not in svg_ids:
            raise ValueError(f"{map_path.name}: panel type or SVG ID differs")
        if panel["type"] == "diagram":
            originals = [*panel.get("nodes", []), *panel.get("edges", [])]
            if len(originals) != len(drawn["elements"]):
                raise ValueError(f"{map_path.name}: diagram element count differs")
            for expected, actual in zip(originals, drawn["elements"]):
                if any(expected.get(key) != actual.get(key) for key in ("id", "source", "from", "to", "label")):
                    raise ValueError(f"{map_path.name}: diagram evidence or relationship differs")
                if "from" in expected and expected["kind"] != actual.get("kind"):
                    raise ValueError(f"{map_path.name}: diagram edge semantics differ")
                if not set(actual["svg_ids"]) <= svg_ids:
                    raise ValueError(f"{map_path.name}: diagram element is absent from the SVG")
                relations_checked += 1
            continue
        if len(panel["series"]) != len(drawn["series"]):
            raise ValueError(f"{map_path.name}: series count differs")
        supported = (panel["type"] in ("bar", "boxplot") and
                     panel.get("yscale", "linear") in ("linear", "log") and
                     panel.get("xscale", "linear") == "linear")
        geometry = GeometryAudit(root_svg, panel, drawn) if supported else None
        if not geometry:
            geometry_out_of_scope.append(drawn["svg_id"])
        datasets = [table(series, spec_path.parent) for series in panel["series"]]
        labels = {}
        if geometry:
            found = dict.fromkeys(row["fields"][series["x"]] for series, data in zip(panel["series"], datasets)
                                  for row in data[0])
            order = panel.get("x_order")
            labels = {label: index for index, label in enumerate(found if order is None else order)}
            if set(labels) != set(found) or (order is not None and len(order) != len(labels)):
                raise ValueError(f"{map_path.name}: source categories differ from x_order")
        total = len(datasets)
        for index, (series, recorded, data) in enumerate(zip(panel["series"], drawn["series"], datasets)):
            source_rows, error_fields, source = data
            series_offset = .78 / total * (index - (total - 1) / 2)
            if source != recorded["source"] or series.get("label") != recorded.get("label"):
                raise ValueError(f"{map_path.name}: series label or source version differs")
            if len(source_rows) != len(recorded["rows"]):
                raise ValueError(f"{map_path.name}: source row count differs")
            for original, mapped in zip(source_rows, recorded["rows"]):
                if any(original[key] != mapped.get(key) for key in ("line", "fields", "cells")):
                    raise ValueError(f"{map_path.name}: source row {original['line']} differs")
                expected_ids = {mapped["svg_id"], *mapped.get("error_svg_ids", [])}
                if panel["type"] == "boxplot" and panel.get("show_observations"):
                    expected_ids.add(mapped["observation_svg_id"])
                if not expected_ids <= svg_ids:
                    raise ValueError(f"{map_path.name}: mapped artist is absent from the SVG")
                plotted = mapped["plotted"]
                fields = original["fields"]
                if panel["type"] == "heatmap":
                    field, channel = series["value"], "value"
                else:
                    field, channel = series["y"], "y"
                if plotted[channel] != float(fields[field]):
                    raise ValueError(f"{map_path.name}: plotted value differs at row {original['line']}")
                if panel["type"] in ("scatter", "line") and "x_order" not in panel:
                    if plotted["x"] != float(fields[series["x"]]):
                        raise ValueError(f"{map_path.name}: plotted x differs at row {original['line']}")
                if error_fields:
                    value = plotted["y"]
                    expected = [value - float(fields[error_fields[0]]),
                                value + float(fields[error_fields[-1]])]
                    if mapped.get("error_extent") != expected or not mapped.get("error_svg_ids"):
                        raise ValueError(f"{map_path.name}: error span differs at row {original['line']}")
                if geometry and panel["type"] == "bar":
                    geometry.bar(mapped, float(fields[series["y"]]), [float(fields[key]) for key in error_fields],
                                 labels[fields[series["x"]]] + series_offset)
                rows_checked += 1
            if panel["type"] == "boxplot":
                groups = {}
                for original, mapped in zip(source_rows, recorded["rows"]):
                    label = original["fields"][series["x"]]
                    values = groups.setdefault((label, mapped["svg_id"]), [])
                    values.append(float(original["fields"][series["y"]]))
                if len(groups) != len(recorded["boxes"]):
                    raise ValueError(f"{map_path.name}: box grouping differs")
                for box in recorded["boxes"]:
                    values = groups[(box["category"], box["svg_id"])]
                    stats = boxplot_stats(values, whis=1.5)[0]
                    if box["n"] != len(values) or not set(box["component_ids"]) <= svg_ids or any(
                        stats[key] != box[key] for key in ("q1", "med", "q3", "whislo", "whishi")
                    ):
                        raise ValueError(f"{map_path.name}: box statistic or component differs")
                    if geometry:
                        geometry.box(box["svg_id"], values, labels[box["category"]] + series_offset)
        if geometry:
            geometry_checked += geometry.count
    for kind, export in mapping["exports"].items():
        output = svg_path if kind == "svg" else in_output(root, export["path"])
        if hashlib.sha256(output.read_bytes()).hexdigest() != export["sha256"]:
            raise ValueError(f"{output.name}: output differs from the mapped {kind.upper()}")
    return {"mapped_rows_rechecked": rows_checked, "diagram_elements_rechecked": relations_checked,
            "svg_geometry_paths_checked": geometry_checked, "other_numeric_panels": geometry_out_of_scope}


def verify_artifacts(root, manifest):
    result = []
    seen = set()
    if not isinstance(manifest, list) or not manifest:
        raise ValueError("artifact manifest must be a nonempty list")
    for item in manifest:
        filename = item["path"]
        path = in_output(root, filename)
        if path in seen:
            raise ValueError(f"duplicate artifact: {filename}")
        seen.add(path)
        ext = path.suffix.lower()
        inspect = {".svg": svg_properties, ".pdf": pdf_properties, ".png": png_properties}.get(ext)
        checks = inspect(path, item) if inspect else {}
        if ext == ".svg":
            checks.update(audit_chart_sources(root, item, path))
        if ext == ".json":
            read_json(path)
        result.append({"path": filename, "bytes": path.stat().st_size,
                       "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), **checks})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--schema", type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    root = args.output.resolve()
    result_path = in_output(root, "result.json")
    case = read_json(args.case)
    result = read_json(result_path)
    verification = verify_contract(case, result, read_json(args.schema) if args.schema else None)
    artifacts = verify_artifacts(root, read_json(args.manifest))
    if args.report.resolve() in {result_path, args.case.resolve(), args.manifest.resolve(),
                                 *(in_output(root, item["path"]) for item in artifacts)}:
        raise ValueError("verification report would overwrite an input or deliverable")
    report = {"case_id": case["case_id"], "result_contract": verification, "artifacts": artifacts}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Verified result.json and {len(artifacts)} declared artifacts")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"Delivery verification failed: {exc}")
