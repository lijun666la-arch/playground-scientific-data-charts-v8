"""Render source-bound figures from a JSON specification and emit an artist map."""
import argparse
import hashlib
import json
import math
import re
import sys
import tempfile
import warnings
from pathlib import Path
from xml.etree import ElementTree

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import colors
from matplotlib.cbook import boxplot_stats
from collections import Counter, defaultdict
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch
from matplotlib.text import Text
from PIL import Image, ImageCms

from figure_quality import (check_data_range, check_layout, font_stack, label_values,
                            node_bounds, place_node)
from source_table import table

PALETTE = ("#176888", "#B25422", "#41765D", "#755297", "#9A7222", "#775246")
MARKERS = ("o", "s", "^", "D", "v", "P")
STYLES = ("-", "--", "-.", ":")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"nonfinite value: {value!r}")
    return result


def ordered(values, explicit):
    found = list(dict.fromkeys(values))
    if explicit is None:
        return found
    if len(set(explicit)) != len(explicit) or set(found) != set(explicit):
        raise ValueError("explicit category order must match observed categories exactly")
    return explicit


def tagged(artist, key, artists):
    artist.set_gid(key)
    artists.append(key)


def axis_labels(ax, axis, labels):
    setter = ax.set_xticks if axis == "x" else ax.set_yticks
    setter(range(len(labels)), labels)


def plot_series(ax, panel, root, prefix, artists, style):
    kind = panel["type"]
    datasets = [(s, *table(s, root)) for s in panel["series"]]
    if not datasets:
        raise ValueError("chart requires series")
    if kind == "bar" and panel.get("yscale", "linear") != "linear":
        raise ValueError("zero-baseline bar chart requires a linear y axis")
    labels = [s.get("label") for s, *_ in datasets]
    if len(datasets) > 1 and (any(not x for x in labels) or len(set(labels)) != len(labels)):
        raise ValueError("multiple series require distinct labels")
    categories = kind in {"bar", "boxplot", "heatmap"} or "x_order" in panel
    if categories:
        xs = ordered((r["fields"][s["x"]] for s, rows, _, _ in datasets for r in rows),
                     panel.get("x_order"))
        x_positions = {label: i for i, label in enumerate(xs)}
        axis_labels(ax, "x", xs)
        if any(len(str(label)) > 12 for label in xs):
            ax.tick_params(axis="x", labelrotation=25)
    if kind == "heatmap" and len(datasets) != 1:
        raise ValueError("heatmap requires one long-form table series")
    summaries = []
    show_observations = panel.get("show_observations", False)
    for i, (s, rows, errors, source) in enumerate(datasets):
        name = f"{prefix}-s{i + 1}"
        palette = style["palette"]
        color = colors.to_hex(s.get("color", palette[i % len(palette)]))
        boxes = []
        label = s.get("label")
        raw_x = [r["fields"][s["x"]] for r in rows]
        x = [x_positions[v] for v in raw_x] if categories else [number(v) for v in raw_x]
        raw_y = [r["fields"][s["y"]] for r in rows]
        if errors and (len(errors) not in (1, 2) or not (panel.get("error_label") or panel.get("note"))):
            raise ValueError("error columns require one/two lengths and their explanation")
        yerr = [[number(r["fields"][column]) for r in rows] for column in errors]
        if any(v < 0 for side in yerr for v in side):
            raise ValueError("error lengths cannot be negative")
        if len(yerr) == 1:
            yerr *= 2
        if kind == "heatmap":
            if errors:
                raise ValueError("heatmap does not encode error lengths")
            ys = ordered(raw_y, panel.get("y_order"))
            y_positions = {label: j for j, label in enumerate(ys)}
            y = [y_positions[v] for v in raw_y]
            values = [number(r["fields"][s["value"]]) for r in rows]
            coords = list(zip(x, y))
            if len(set(coords)) != len(coords) or len(coords) != len(xs) * len(ys):
                raise ValueError("heatmap requires a full rectangle with unique cells")
            matrix = [[0.0 for _ in xs] for _ in ys]
            for (col, row), value in zip(coords, values):
                matrix[row][col] = value
            mesh = ax.pcolormesh(matrix, cmap=panel.get("cmap", "cividis"),
                                 vmin=panel.get("vmin"), vmax=panel.get("vmax"))
            tagged(mesh, name, artists)
            ax.set_xlim(0, len(xs))
            ax.set_ylim(len(ys), 0)
            ax.set_xticks([j + .5 for j in range(len(xs))], xs)
            ax.set_yticks([j + .5 for j in range(len(ys))], ys)
            ax.figure.colorbar(mesh, ax=ax, label=panel.get("colorbar_label"))
            for row, col, level, value in zip(rows, x, y, values):
                row.update(svg_id=name, mesh_path_index=level * len(xs) + col,
                           plotted={"x": col + .5, "y": level + .5, "value": value})
        elif kind == "boxplot":
            if errors:
                raise ValueError("boxplot requires raw observations, with no error columns")
            groups = defaultdict(list)
            for position, value, row in zip(x, raw_y, rows):
                groups[position].append((number(value), row))
            width = .78 / len(datasets)
            for index, (position, group) in enumerate(sorted(groups.items())):
                values, source_rows = zip(*group)
                if min(values) <= 0 and panel.get("yscale") == "log":
                    raise ValueError("log boxplots require positive observations")
                stats = boxplot_stats(values, whis=1.5)[0]
                center = position + width * (i - (len(datasets) - 1) / 2)
                handles = ax.bxp([stats], positions=[center], widths=width * .88,
                                 patch_artist=True, manage_ticks=False, showfliers=not show_observations,
                                 boxprops={"facecolor": color, "linewidth": style["line_width_pt"]},
                                 medianprops={"color": "#1b1b1b"})
                key = f"{name}-box{index + 1}"
                ids = []
                for component, handles_of_kind in handles.items():
                    for j, artist in enumerate(handles_of_kind):
                        artist_id = key if component == "boxes" else f"{key}-{component}-{j + 1}"
                        tagged(artist, artist_id, artists)
                        ids.append(artist_id)
                if index == 0 and label:
                    handles["boxes"][0].set_label(label)
                summary = {k: float(stats[k]) for k in ("q1", "med", "q3", "whislo", "whishi")}
                boxes.append({"svg_id": key, "component_ids": ids, "category": xs[position],
                              "n": len(values), "rule": "1.5 IQR", **summary})
                occurrences = Counter(values)
                seen_values = Counter()
                for value, row in group:
                    row.update(svg_id=key, plotted={"x": center, "y": value})
                    if show_observations:
                        count = occurrences[value]
                        index = seen_values[value]
                        seen_values[value] += 1
                        spread = min(.18, .035 * (count - 1)) * width
                        offset = index / (count - 1) - .5 if count > 1 else 0
                        point_x = center + width * .26 + spread * offset
                        point, = ax.plot(point_x, value, marker="o", linestyle="none", markersize=3.5,
                                         markerfacecolor="white", markeredgecolor="#253244",
                                         markeredgewidth=.65, zorder=4)
                        point_id = f"{key}-observation-r{row['line']}"
                        tagged(point, point_id, artists)
                        row.update(observation_svg_id=point_id, observation_x=point_x)
            ax.set_xlim(-.5, len(xs) - .5)
        else:
            y = [number(v) for v in raw_y]
            if panel.get("xscale") == "log" and (categories or min(x) <= 0):
                raise ValueError("log x axis requires positive numeric x values")
            if panel.get("yscale") == "log" and any(
                value - (yerr[0][j] if yerr else 0) <= 0 for j, value in enumerate(y)
            ):
                raise ValueError("log y axis requires positive values and lower error bounds")
            if kind == "bar":
                if len(set(x)) != len(x):
                    raise ValueError("duplicate category within bar series")
                width = .78 / len(datasets)
                x = [v + width * (i - (len(datasets) - 1) / 2) for v in x]
                marks = ax.bar(x, y, width=width * .90, color=color, label=label).patches
            else:
                marker = MARKERS[i % len(MARKERS)]
                if kind == "line":
                    line, = ax.plot(x, y, color=color, linewidth=style["line_width_pt"],
                                    linestyle=STYLES[i % len(STYLES)])
                    tagged(line, f"{name}-line", artists)
                marks = []
                for j, (a, b) in enumerate(zip(x, y)):
                    mark, = ax.plot(a, b, linestyle="none", marker=marker, markersize=style["marker_size_pt"],
                                    color=color, label=label if j == 0 else None)
                    marks.append(mark)
            for j, (row, mark) in enumerate(zip(rows, marks)):
                key = f"{name}-r{row['line']}"
                tagged(mark, key, artists)
                row.update(svg_id=key, plotted={"x": x[j], "y": y[j]})
                if yerr:
                    spans = [[yerr[0][j]], [yerr[1][j]]]
                    bars = ax.errorbar(x[j], y[j], yerr=spans, fmt="none",
                                       ecolor="#273344", capsize=2.5, linewidth=style["error_width_pt"])
                    error_ids = []
                    for n, group in enumerate((*bars.lines[1], *bars.lines[2])):
                        error_key = f"{key}-error-{n + 1}"
                        tagged(group, error_key, artists)
                        error_ids.append(error_key)
                    row.update(error_svg_ids=error_ids,
                               error_extent=[y[j] - spans[0][0], y[j] + spans[1][0]])
        summary = {"label": label, "source": source, "rows": rows, "color": color}
        if boxes:
            summary["boxes"] = boxes
        summaries.append(summary)
    if kind != "heatmap":
        ax.set_axisbelow(True)
        if style["gridlines"]:
            ax.grid(axis="y", color="#DAE2E9", linewidth=.55)
    if "reference_y" in panel:
        tagged(ax.axhline(number(panel["reference_y"]), color="#596575", ls="--", lw=.9,
                          label=panel.get("reference_label")), f"{prefix}-reference", artists)
    if (any(labels) or panel.get("reference_label")) and panel.get("legend", True) and kind != "heatmap":
        ax.legend(frameon=False, loc=panel.get("legend_loc", style["legend_loc"]))
    if kind == "bar":
        low, high = ax.get_ylim()
        ax.set_ylim(0 if low >= -.05 * max(abs(high), 1e-12) and
                    all(r["plotted"]["y"] >= 0 and r.get("error_extent", [0])[0] >= 0
                        for series in summaries for r in series["rows"]) else low, high)
    return summaries


EDGE = {
    "flow": ("-|>", "-", "Directed flow"),
    "inhibition": ("-[", "-", "Inhibition"),
    "association": ("-", "-", "Association"),
    "hypothesis": ("-|>", "--", "Hypothesis"),
}


def diagram(ax, panel, prefix, artists):
    nodes = {}
    seen = set()
    evidence = []
    node_text, edge_text, occupied = [], [], []
    flexible = panel.get("layout_flexible", False)
    shift = number(panel.get("max_shift", .24))
    if not 0 <= shift <= .5:
        raise ValueError("max_shift must be within 0–0.5 axes units")
    for node in panel["nodes"]:
        key = node["id"]
        if key in nodes or not re.fullmatch(r"[A-Za-z0-9_-]+", key) or not node["source"] or not node["label"]:
            raise ValueError(f"node requires a unique simple ID, label and source: {key}")
        x, y, w, h = map(number, (node["x"], node["y"], node.get("w", .22), node.get("h", .15)))
        if w <= 0 or h <= 0:
            raise ValueError(f"node dimensions must be positive: {key}")
        original = [x, y]
        try:
            x, y = place_node(x, y, w, h, occupied, flexible, shift)
        except ValueError as exc:
            raise ValueError(f"{key}: {exc}") from exc
        occupied.append(node_bounds(x, y, w, h))
        box = FancyBboxPatch((x - w/2, y - h/2), w, h, boxstyle="round,pad=0,rounding_size=.018",
                             facecolor=node.get("fill", "#E8F3F7"), edgecolor="#4F7180", zorder=3)
        ax.add_patch(box)
        node_id = f"{prefix}-node-{key}"
        text = ax.text(x, y, node["label"], ha="center", va="center", zorder=4)
        tagged(box, node_id, artists)
        tagged(text, f"{node_id}-label", artists)
        node_text.append((text, box))
        evidence.append({**node, "kind": "node", "requested_position": original,
                         "rendered_position": [x, y], "svg_ids": [node_id, f"{node_id}-label"]})
        nodes[key] = (x, y, box)
    kinds = {}
    for edge in panel.get("edges", []):
        key, kind = edge["id"], edge["kind"]
        if key in seen or not re.fullmatch(r"[A-Za-z0-9_-]+", key) or not edge["source"]:
            raise ValueError(f"edge requires a unique simple ID and source: {key}")
        seen.add(key)
        x1, y1, a = nodes[edge["from"]]
        x2, y2, b = nodes[edge["to"]]
        if (x1, y1) == (x2, y2):
            raise ValueError("self or coincident edges require custom routing")
        arrow, style, legend = EDGE[kind]
        bend = number(edge.get("bend", 0))
        item = FancyArrowPatch((x1, y1), (x2, y2), patchA=a, patchB=b,
                               connectionstyle=f"arc3,rad={bend}", arrowstyle=arrow,
                               mutation_scale=12, linestyle=style, color="#34475A", linewidth=1.25)
        ax.add_patch(item)
        edge_id = f"{prefix}-edge-{key}"
        tagged(item, edge_id, artists)
        ids = [edge_id]
        if edge.get("label"):
            tag = ax.text((x1+x2)/2, (y1+y2)/2 + .055, edge["label"], ha="center", va="bottom",
                          fontsize="small", bbox={"facecolor": "white", "edgecolor": "none", "pad": 1})
            ids.append(f"{edge_id}-label")
            tagged(tag, ids[-1], artists)
            edge_text.append(tag)
        evidence.append({**edge, "svg_ids": ids})
        kinds[kind] = legend
    if panel.get("legend", True) and kinds:
        legend_names = panel.get("legend_labels", {})
        glyphs = {"flow": "→", "inhibition": "⊣", "association": "—", "hypothesis": "⇢"}
        handles = [Patch(facecolor="none", edgecolor="none",
                         label=f"{glyphs[kind]}  {legend_names.get(kind, label)}")
                   for kind, label in kinds.items()]
        ax.legend(handles=handles, frameon=False, loc="lower center",
                  ncol=min(len(handles), 2), handlelength=0, handletextpad=0)
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.set_axis_off()
    return evidence, node_text, edge_text


def resolve_style(spec, spec_path):
    default = {"font_size_pt": 9, "line_width_pt": 1.5, "error_width_pt": .85,
               "marker_size_pt": 4, "axis_width_pt": .8, "palette": list(PALETTE),
               "legend_loc": "best", "gridlines": True, "panel_lettercase": "upper", "w_pad_inches": .04167, "h_pad_inches": .04167,
               "wspace": .02, "hspace": .02}
    path = spec.get("style_profile")
    profile = (spec_path.parent / path).resolve() if path else None
    supplied = json.loads(profile.read_text(encoding="utf-8")) if profile else {}
    metadata = {"name", "source", "version", "font_family", "columns", "size_inches"}
    if set(supplied) - (default.keys() | metadata):
        raise ValueError(f"unknown style keys: {sorted(set(supplied) - (default.keys() | metadata))}")
    style = {**default, **supplied}
    for key, value in default.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            style[key] = number(style[key])
            if style[key] < 0 or (key.endswith("_pt") and style[key] == 0):
                raise ValueError(f"invalid style measure: {key}")
    if not isinstance(style["gridlines"], bool) or style["panel_lettercase"] not in ("upper", "lower"):
        raise ValueError("invalid gridlines or panel_lettercase")
    if not isinstance(style["palette"], list) or not style["palette"]:
        raise ValueError("style palette must be a nonempty list")
    style["palette"] = [colors.to_hex(item) for item in style["palette"]]
    if profile:
        style.update(profile=path, profile_sha256=sha256(profile))
    return style


def draw_annotations(ax, panel, prefix, artists):
    entries = []
    for index, entry in enumerate(panel.get("annotations", []), 1):
        label, key = entry["label"], f"{prefix}-annotation-{index}"
        if not label or not entry.get("source"):
            raise ValueError("annotation requires a label and source")
        x, y = number(entry["x"]), number(entry["y"])
        if not (min(ax.get_xlim()) <= x <= max(ax.get_xlim()) and min(ax.get_ylim()) <= y <= max(ax.get_ylim())):
            raise ValueError(f"annotation lies outside axes: {label}")
        tagged(ax.text(x, y, label, ha="center", va="bottom"), key, artists)
        entries.append({**entry, "svg_id": key})
    return entries


def render(spec, spec_path, dest):
    stem = spec.get("stem", "figure")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", stem):
        raise ValueError("stem must be a simple filename")
    panels = spec["panels"]
    style = resolve_style(spec, spec_path)
    columns = int(spec.get("columns", style.get("columns", min(2, len(panels)))))
    if not panels or not 1 <= columns <= len(panels):
        raise ValueError("provide panels and a positive column count")
    rows = math.ceil(len(panels) / columns)
    dpi = int(spec.get("dpi", 300))
    width, height = map(number, spec.get("size_inches", style.get("size_inches", [4.2 * columns, 3.2 * rows])))
    if min(dpi, width, height) <= 0 or width * height * dpi**2 > 120_000_000:
        raise ValueError("invalid or oversized raster dimensions")
    family = spec.get("font_family", style.get("font_family", "DejaVu Sans"))
    plt.rcParams.update({"svg.fonttype": "none", "svg.hashsalt": "source-bound-figures",
                         "pdf.fonttype": 42, "font.family": family, "font.size": style["font_size_pt"],
                         "axes.linewidth": style["axis_width_pt"],
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.labelcolor": "#253244", "text.color": "#253244"})
    fig, axes = plt.subplots(rows, columns, figsize=(width, height), layout="constrained", squeeze=False)
    fig.get_layout_engine().set(w_pad=style["w_pad_inches"], h_pad=style["h_pad_inches"],
                                wspace=style["wspace"], hspace=style["hspace"])
    artists, maps, layout = [], [], []
    caption_lines = []
    if spec.get("notes_position", "axis") not in ("axis", "figure_caption"):
        raise ValueError("notes_position must be axis or figure_caption")
    for i, (ax, panel) in enumerate(zip(axes.flat, panels)):
        prefix = f"panel-{i + 1}"
        tagged(ax, prefix, artists)
        kind = panel["type"]
        node_text, edge_text = [], []
        if kind == "diagram":
            elements, node_text, edge_text = diagram(ax, panel, prefix, artists)
            detail = {"elements": elements}
        elif kind in {"bar", "line", "scatter", "boxplot", "heatmap"}:
            if kind != "heatmap":
                ax.set(xscale=panel.get("xscale", "linear"), yscale=panel.get("yscale", "linear"))
            detail = {"series": plot_series(ax, panel, spec_path.parent, prefix, artists, style)}
            if "xlim" in panel:
                ax.set_xlim(*panel["xlim"])
            if "ylim" in panel:
                if kind == "bar" and not panel["ylim"][0] <= 0 <= panel["ylim"][1]:
                    raise ValueError("bar y limits must include zero baseline")
                ax.set_ylim(*panel["ylim"])
            detail["annotations"] = draw_annotations(ax, panel, prefix, artists)
            edge_text = list(ax.texts)
            detail["data_audit"] = check_data_range(ax, panel, detail["series"])
            detail["rendered_y_domain"] = list(ax.get_ylim())
            detail["rendered_x_domain"] = list(ax.get_xlim())
            ax.set(xlabel=panel.get("xlabel", ""), ylabel=panel.get("ylabel", ""))
        else:
            raise ValueError(f"unsupported panel type: {kind}")
        title = panel.get("title", "")
        automatic_marker = chr(65 + i) if 1 < len(panels) <= 26 else ""
        if style["panel_lettercase"] == "lower":
            automatic_marker = automatic_marker.lower()
        marker = panel.get("panel_label", automatic_marker)
        if title or marker:
            ax.set_title("  ".join(filter(None, (marker, title))), loc="left", weight="bold", pad=9)
        notes = "\n".join(dict.fromkeys(filter(None, (panel.get("error_label"), panel.get("note")))))
        caption = []
        if notes:
            if spec.get("notes_position") == "figure_caption":
                caption = [f"{marker}. {line}" if marker else line for line in notes.splitlines()]
                caption_lines.extend(caption)
            elif kind == "diagram":
                ax.text(.02, .98, notes, transform=ax.transAxes, va="top", fontsize=8)
            else:
                ax.set_xlabel("\n".join(filter(None, (panel.get("xlabel"), notes))))
        legend = ax.get_legend()
        labels = [label.get_text() for label in legend.get_texts()] if legend else []
        maps.append({"svg_id": prefix, "type": kind, "title": title, "panel_label": marker,
                     "xlabel": panel.get("xlabel", ""), "ylabel": panel.get("ylabel", ""),
                     "error_label": panel.get("error_label", ""), "legend_labels": labels,
                     "caption_lines": caption,
                     "legend_loc": panel.get("legend_loc", style["legend_loc"]) if legend and kind != "diagram" else None,
                     "xscale": ax.get_xscale(), "yscale": ax.get_yscale(), **detail})
        layout.append((ax, node_text, edge_text))
    for ax in list(axes.flat)[len(panels):]:
        ax.remove()
    if spec.get("title"):
        fig.suptitle(spec["title"], weight="bold")
    if caption_lines:
        footer_height = (10 * len(caption_lines) + 9) / (72 * height)
        if footer_height > .35:
            raise ValueError("figure caption is too long for the canvas; use a separate figure legend")
        fig.get_layout_engine().set(rect=(0, footer_height, 1, 1 - footer_height))
        footer = fig.text(.05, .025, "\n".join(caption_lines), va="bottom", ha="left", fontsize=8)
        tagged(footer, "figure-caption", artists)
    actual_text = [t.get_text() for t in fig.findobj(Text)]
    fonts = font_stack(family, spec.get("fallback_fonts", []), [*label_values(spec), *actual_text])
    families = [name for name, _ in fonts]
    plt.rcParams["font.family"] = families
    for text in fig.findobj(Text):
        text.set_fontfamily(families)
    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter("always")
        check_layout(fig, layout)
        for ext, meta in (("svg", {"Date": None}), ("pdf", {"CreationDate": None, "ModDate": None}), ("png", None)):
            fig.savefig(dest / f"{stem}.{ext}", dpi=dpi, transparent=spec.get("transparent", False),
                        metadata=meta)
    plt.close(fig)
    messages = sorted({str(item.message) for item in observed})
    if any(re.search(r"Glyph \d+.*missing|constrained_layout not applied", message, re.I)
           for message in messages):
        raise ValueError("render failed font or layout checks: " + "; ".join(messages[:5]))
    if spec.get("png_profile") == "sRGB":
        raster_path = dest / f"{stem}.png"
        with Image.open(raster_path) as raster:
            pixels = raster.copy()
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        pixels.save(raster_path, dpi=(dpi, dpi), icc_profile=profile)
    elif spec.get("png_profile") is not None:
        raise ValueError("png_profile must be sRGB; use a color-managed renderer for other profiles")
    svg = ElementTree.parse(dest / f"{stem}.svg").getroot()
    ids = [node.attrib["id"] for node in svg.iter() if "id" in node.attrib]
    if set(artists) - set(ids) or len(ids) != len(set(ids)):
        raise ValueError("missing mapped SVG ID or duplicate exported ID")
    with Image.open(dest / f"{stem}.png") as png:
        png.load()
        if png.size != (int(width * dpi), int(height * dpi)) or any(
            abs(value - dpi) > .05 for value in png.info.get("dpi", (0, 0))
        ):
            raise ValueError("PNG pixels or DPI do not match the drawing specification")
        if not spec.get("transparent") and "A" in png.getbands() and png.getchannel("A").getextrema() != (255, 255):
            raise ValueError("opaque PNG contains transparent pixels")
        raster = {"pixels": list(png.size), "mode": png.mode, "dpi": png.info.get("dpi")}
    outputs = {ext: {"path": f"{stem}.{ext}", "sha256": sha256(dest / f"{stem}.{ext}")}
               for ext in ("svg", "png", "pdf")}
    report = {"spec": spec_path.name, "spec_sha256": sha256(spec_path), "panels": maps,
              "style": {**style, "applied_font_family": family, "columns": columns,
                        "size_inches": [width, height]},
              "exports": outputs, "matplotlib_version": matplotlib.__version__,
              "svg_editable_text_nodes": len(svg.findall(".//{http://www.w3.org/2000/svg}text")),
              "svg_viewBox": svg.attrib["viewBox"], "raster": raster, "size_inches": [width, height],
              "font_family_requested": family, "resolved_primary_font": Path(fonts[0][1]).name,
              "fonts": [{"family": name, "file": Path(path).name} for name, path in fonts],
              "layout_verified_on_agg": True, "warnings": messages}
    (dest / f"{stem}-map.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return stem


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    spec = args.spec.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".figure-", dir=args.out) as temp:
        stage = Path(temp)
        stem = render(json.loads(spec.read_text(encoding="utf-8")), spec, stage)
        if any((args.out / item.name).resolve() == spec for item in stage.iterdir()):
            raise ValueError("output would overwrite the specification")
        for item in sorted(stage.iterdir(), key=lambda p: p.name.endswith("-map.json")):
            item.replace(args.out / item.name)
    print(f"Exported {stem}.svg, {stem}.png, {stem}.pdf and {stem}-map.json")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"Drawing failed: {exc}")
