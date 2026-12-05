"""Figure checks in data coordinates and on the actual Agg layout."""
import math
import re
from functools import lru_cache
from itertools import combinations

from matplotlib import font_manager
from matplotlib.ft2font import FT2Font

PREFERRED_FONTS = (
    "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Zen Hei",
    "Hiragino Sans GB", "Microsoft YaHei", "Arial Unicode MS",
)


@lru_cache(maxsize=64)
def codepoints(path):
    return set(FT2Font(path).get_charmap())


def font_stack(primary, extra, labels):
    primary_path = font_manager.findfont(primary, fallback_to_default=False)
    required = {ord(char) for label in labels for char in label if not char.isspace()}
    missing = required - codepoints(primary_path)
    stack = [(primary, primary_path)]
    known = {item.name for item in font_manager.fontManager.ttflist}
    if not missing:
        return stack
    for candidate in dict.fromkeys([*extra, *PREFERRED_FONTS, *sorted(known)]):
        if candidate not in known or candidate == primary:
            continue
        path = font_manager.findfont(candidate, fallback_to_default=False)
        present = missing & codepoints(path)
        if present:
            stack.append((candidate, path))
            missing -= present
            if not missing:
                return stack
    raise ValueError("no installed font covers " + ", ".join(f"U+{char:04X}" for char in sorted(missing)[:12]))


def label_values(spec):
    """Collect display labels, including category order and annotations."""
    display_keys = {
        "title", "label", "xlabel", "ylabel", "panel_label", "note", "error_label",
        "colorbar_label", "reference_label",
    }
    charts = [spec, *spec["panels"]]
    for item in charts:
        for key in display_keys:
            if item.get(key):
                yield str(item[key])
        for field in ("x_order", "y_order"):
            yield from item.get(field) or ()
        yield from item.get("legend_labels", {}).values()
        for field in ("nodes", "edges", "series", "annotations"):
            for part in item.get(field, ()):
                if part.get("label"):
                    yield part["label"]


def boxes_overlap(a, b, padding=0):
    return (min(a[2], b[2]) - max(a[0], b[0]) > -padding and
            min(a[3], b[3]) - max(a[1], b[1]) > -padding)


def node_bounds(x, y, w, h):
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def place_node(x, y, w, h, placed, flexible, shift):
    def fits(a, b):
        bounds = node_bounds(a, b, w, h)
        return (0 <= bounds[0] and 0 <= bounds[1] and bounds[2] <= 1 and bounds[3] <= 1
                and not any(boxes_overlap(bounds, other, .045) for other in placed))

    if fits(x, y):
        return x, y
    if flexible:
        steps = math.ceil(shift / .025)
        candidates = [(i * .025, j * .025) for i in range(-steps, steps + 1)
                      for j in range(-steps, steps + 1) if math.hypot(i, j) * .025 <= shift]
        for dx, dy in sorted(candidates, key=lambda d: (math.hypot(*d), abs(d[0]), d)):
            if fits(x + dx, y + dy):
                return x + dx, y + dy
    raise ValueError("node overlaps another node or cannot fit within the requested layout")


def wrap_to_fit(text, container, renderer):
    """Wrap at spaces or CJK boundaries within a node while preserving its label."""
    label = text.get_text()
    bounds = container.get_window_extent(renderer)
    width = bounds.width * .87
    height = bounds.height * .87
    original_size = text.get_fontsize()
    sizes = [original_size, *range(math.ceil(original_size) - 1, 6, -1)]
    for size in sizes:
        text.set_fontsize(size)
        props = text.get_fontproperties()

        def fits(value):
            return renderer.get_text_width_height_descent(value, props, ismath=False)[0] <= width

        lines = []
        for paragraph in label.split("\n"):
            tokens = re.findall(r"[^\s\u2e80-\u9fff\uf900-\ufaff]+|[\u2e80-\u9fff\uf900-\ufaff]|\s+", paragraph)
            line = ""
            for token in tokens:
                if fits(line + token.rstrip()):
                    line += token
                else:
                    lines.append(line.rstrip())
                    line = token.lstrip()
            lines.append(line.rstrip())
        text.set_text("\n".join(lines))
        rect = text.get_window_extent(renderer)
        if rect.width <= width and rect.height <= height:
            return
    raise ValueError(f"node label does not fit at readable size: {label!r}")


def check_data_range(ax, panel, rows):
    kind = panel["type"]
    xlo, xhi = sorted(ax.get_xlim())
    ylo, yhi = sorted(ax.get_ylim())
    misses = []
    for series in rows:
        for row in series["rows"]:
            vals = row["plotted"]
            x, y = vals["x"], vals["y"]
            h = .39 * .90 / len(rows) if kind == "bar" else .5 if kind == "heatmap" else 0
            lo, hi = row.get("error_extent", [y, y])
            if kind == "bar":
                lo, hi = min(0, lo), max(0, hi)
            elif kind == "heatmap":
                lo, hi = y - .5, y + .5
            if not (xlo <= x - h <= x + h <= xhi and ylo <= lo <= hi <= yhi):
                misses.append(row["svg_id"])
            if kind == "heatmap" and not panel.get("vmin", -math.inf) <= vals["value"] <= panel.get("vmax", math.inf):
                misses.append(f"{row['svg_id']}[{row['mesh_path_index']}] color scale")
    if "reference_y" in panel and not ylo <= float(panel["reference_y"]) <= yhi:
        misses.append("reference line")
    reason = panel.get("clipping_reason", "")
    if misses and not isinstance(reason, str):
        raise ValueError("clipping_reason must be text")
    if misses and not reason.strip():
        raise ValueError(f"plotted data or annotations would be clipped: {', '.join(misses[:8])}")
    return {"xlim": [xlo, xhi], "ylim": [ylo, yhi],
            "clipped_marks": sorted(set(misses)), "clipping_reason": reason if misses else None}


def _label_boxes(texts, renderer):
    return [(element.get_text(), element.get_window_extent(renderer).extents)
            for element in texts if element.get_visible() and element.get_text()]


def axis_texts(ax, name):
    if not ax.axison:
        return []
    axis = ax.xaxis if name == "x" else ax.yaxis
    if not axis.get_visible():
        return []
    lower, upper = sorted(ax.get_xlim() if name == "x" else ax.get_ylim())
    index = 0 if name == "x" else 1
    return [label for label in axis.get_ticklabels()
            if lower <= label.get_position()[index] <= upper]


def check_layout(fig, panels):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    for _, node_text, _ in panels:
        for text, box in node_text:
            wrap_to_fit(text, box, renderer)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    left, bottom, right, top = fig.bbox.extents
    texts = list(fig.texts)
    for ax in fig.axes:
        texts.extend([ax.title, *ax.texts])
        if ax.axison:
            texts.extend([ax.xaxis.label, ax.yaxis.label, ax.xaxis.get_offset_text(),
                          ax.yaxis.get_offset_text(), *axis_texts(ax, "x"), *axis_texts(ax, "y")])
        if ax.get_legend():
            texts.extend(ax.get_legend().get_texts())
    for label, (x0, y0, x1, y1) in _label_boxes(texts, renderer):
        if x0 < left - 1 or y0 < bottom - 1 or x1 > right + 1 or y1 > top + 1:
            raise ValueError(f"label extends off the figure: {label!r}")
    for ax, node_text, edge_text in panels:
        occupied = [box.get_window_extent(renderer).extents for _, box in node_text]
        edge_boxes = _label_boxes(edge_text, renderer)
        if ax.axison:
            x0, y0, x1, y1 = ax.get_window_extent(renderer).extents
            for label, (a, b, c, d) in edge_boxes:
                if a < x0 or b < y0 or c > x1 or d > y1:
                    raise ValueError(f"annotation extends off the panel: {label!r}")
            legend = ax.get_legend()
            if legend and any(boxes_overlap(rect, legend.get_window_extent(renderer).extents)
                              for _, rect in edge_boxes):
                raise ValueError("annotation overlaps the legend")
        if any(boxes_overlap(bbox, bounds) for _, bbox in edge_boxes for bounds in occupied):
            raise ValueError("a diagram edge label overlaps a node")
        groups = [axis_texts(ax, "x"), axis_texts(ax, "y"), edge_text]
        for group in groups:
            for (a, box_a), (b, box_b) in combinations(_label_boxes(group, renderer), 2):
                if boxes_overlap(box_a, box_b):
                    raise ValueError(f"labels overlap: {a!r} and {b!r}")

