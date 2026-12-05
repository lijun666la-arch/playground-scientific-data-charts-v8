"""Check numeric marks in the SVG emitted by the Skill's Matplotlib backend."""
import math
import re
from statistics import median, quantiles

SVG = "{http://www.w3.org/2000/svg}"
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


class GeometryAudit:
    def __init__(self, root, panel, drawn):
        self.tree = root
        self.nodes = {item.get("id"): item for item in root.iter() if item.get("id")}
        self.parents = {child: parent for parent in root.iter() for child in parent}
        self.panel = drawn["svg_id"]
        self.scale = panel.get("yscale", "linear")
        self.domain = panel.get("ylim", drawn.get("rendered_y_domain", drawn["data_audit"]["ylim"]))
        self.x_domain = panel.get("xlim", drawn.get("rendered_x_domain", drawn["data_audit"]["xlim"]))
        self.rect = None
        self.count = 0

    def svg_path(self, svg_id):
        group = self.nodes[svg_id]
        paths = list(group.iter(SVG + "path"))
        if len(paths) != 1:
            raise ValueError(f"{svg_id}: expected one editable SVG path")
        element = path = paths[0]
        while element is not None:
            if element.get("transform") or element.get("display") == "none" or element.get("visibility") == "hidden":
                raise ValueError(f"{svg_id}: transformed or hidden SVG geometry needs review")
            if element is self.nodes[self.panel]:
                break
            element = self.parents.get(element)
        if element is None:
            raise ValueError(f"{svg_id}: SVG mark is outside its expected panel")
        clip = re.fullmatch(r"url\(#([^\s)]+)\)", path.get("clip-path", ""))
        rect = self.nodes[clip[1]].find(SVG + "rect") if clip else None
        if rect is None or rect.get("transform"):
            raise ValueError(f"{svg_id}: missing usable panel clipping rectangle")
        data = tuple(float(rect.attrib[key]) for key in ("x", "y", "width", "height"))
        if not all(math.isfinite(v) for v in data) or min(data[2:]) <= 0:
            raise ValueError(f"{svg_id}: invalid clipping rectangle")
        if self.rect is None:
            self.rect = data
        if data != self.rect:
            raise ValueError(f"{svg_id}: inconsistent panel clipping rectangle")
        points = path.get("d", "")
        coords = re.findall(rf"[ML]\s+({NUMBER})\s+({NUMBER})(?=\s|$)", points)
        residue = re.sub(rf"[ML]\s+{NUMBER}\s+{NUMBER}(?=\s|$)", "", points)
        if not coords or re.sub(r"[Zz\s]", "", residue):
            raise ValueError(f"{svg_id}: unsupported editable SVG path commands")
        self.count += 1
        return [(float(x), float(y)) for x, y in coords]

    def compare(self, svg_id, values, *, vertices=None, x_center=None):
        points = self.svg_path(svg_id)
        if vertices is not None and len(points) != vertices:
            raise ValueError(f"{svg_id}: unexpected SVG vertex count")
        lo, hi = self.domain
        if self.scale == "log":
            lo, hi = math.log10(lo), math.log10(hi)
            values = [math.log10(y) for y in values]
        if not math.isfinite(hi - lo) or hi == lo:
            raise ValueError(f"{self.panel}: invalid y-axis calibration")
        _, top, _, height = self.rect
        predicted = sorted(top + height * (hi - y) / (hi - lo) for y in values)
        observed = sorted({y for _, y in points})
        if len(observed) != len(predicted) or any(
            not math.isclose(a, b, rel_tol=0, abs_tol=.005) for a, b in zip(predicted, observed)
        ):
            raise ValueError(f"{svg_id}: SVG y geometry differs from source values"
                             f" (expected {predicted}, found {observed} in SVG units)")
        if x_center is not None:
            left, _, width, _ = self.rect
            start, end = self.x_domain
            if not math.isfinite(end - start) or end == start:
                raise ValueError(f"{self.panel}: invalid x-axis calibration")
            expected = left + width * (x_center - start) / (end - start)
            xs = [x for x, _ in points]
            actual = (min(xs) + max(xs)) / 2
            if not math.isclose(expected, actual, rel_tol=0, abs_tol=.005):
                raise ValueError(f"{svg_id}: SVG x geometry differs from source category/series"
                                 f" (expected {expected:.5f}, found {actual:.5f} in SVG units)")

    def bar(self, row, value, errors, x_center):
        mark = row["svg_id"]
        self.compare(mark, [0] if value == 0 else [0, value], vertices=4, x_center=x_center)
        if errors:
            lo, hi = value - errors[0], value + errors[-1]
            self.compare(row["error_svg_ids"][-1], [lo] if lo == hi else [lo, hi], vertices=2, x_center=x_center)

    def box(self, key, values, x_center):
        if len(values) == 1:
            q1 = q3 = values[0]
        else:
            q1, _, q3 = quantiles(values, n=4, method="inclusive")
        inner = [v for v in values if q1 - 1.5 * (q3 - q1) <= v <= q3 + 1.5 * (q3 - q1)]
        low = min([q1, *inner])
        high = max([q3, *inner])
        self.compare(key, sorted({q1, q3}), vertices=5, x_center=x_center)
        self.compare(f"{key}-medians-1", [median(values)], vertices=2, x_center=x_center)
        self.compare(f"{key}-whiskers-1", sorted({q1, low}), vertices=2, x_center=x_center)
        self.compare(f"{key}-whiskers-2", sorted({q3, high}), vertices=2, x_center=x_center)
