"""Cross-check a mechanism against the independent source-derived relation plan."""
from math import hypot
import re

SVG = "{http://www.w3.org/2000/svg}"
NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
STYLES = {
    "intervention": {"flow", "inhibition"},
    "direct_observation": {"flow", "inhibition", "association"},
    "association": {"association"},
    "hypothesis": {"hypothesis"},
}
FIELDS = ("from", "to", "kind", "condition", "evidence")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def points(path):
    nums = [float(x) for x in NUMBER.findall(path.get("d", ""))]
    require(len(nums) >= 4 and len(nums) % 2 == 0, "cannot inspect rendered mechanism path")
    return list(zip(nums[::2], nums[1::2]))


def center(node):
    path = node.find(SVG + "path")
    require(path is not None, "cannot inspect rendered mechanism node")
    xx, yy = zip(*points(path))
    return (min(xx) + max(xx)) / 2, (min(yy) + max(yy)) / 2


def distance(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


def audit_direction(ids, arrow, first, last, kind):
    paths = ids[arrow].findall(SVG + "path")
    require(paths, f"{arrow}: no rendered connector")
    start, *controls, end = points(paths[0])
    source, target = center(ids[first]), center(ids[last])
    forward = distance(start, source) < distance(start, target) and distance(end, target) < distance(end, source)
    reverse = distance(end, source) < distance(end, target) and distance(start, target) < distance(start, source)
    if kind == "association":
        require(len(paths) == 1 and (forward or reverse),
                f"{arrow}: association must be rendered as an undirected connection")
        return
    require(forward, f"{arrow}: rendered direction differs from the source relation")
    if kind in {"flow", "hypothesis"}:
        require(len(paths) == 2, f"{arrow}: expected a rendered arrowhead")
        a, tip, b = points(paths[1])
        prior = controls[-1] if controls else start
        dx, dy = end[0] - prior[0], end[1] - prior[1]
        require(distance(tip, end) <= .01 and all((tip[0] - x) * dx + (tip[1] - y) * dy > 0
                                                 for x, y in (a, b)),
                f"{arrow}: arrowhead does not point toward the expected target")
    if kind == "hypothesis":
        require("stroke-dasharray:" in paths[0].get("style", ""),
                f"{arrow}: uncertain relation must use a dashed shaft")


def audit_mechanism(ids, entries, expected, mapping):
    require(isinstance(expected, list) and expected, "mechanism requires source-derived relation expectations")
    by_id = {}
    for entry in entries:
        key = entry["svg_id"]
        require(key not in by_id, f"{key}: duplicate mechanism evidence entry")
        by_id[key] = entry
    planned = [e["svg_id"] for e in expected]
    require(len(set(planned)) == len(planned), "duplicate mechanism expectation")
    if mapping is not None:
        elements = [element for panel in mapping["panels"] if panel["type"] == "diagram"
                    for element in panel["elements"]]
        drawn = {element["svg_ids"][0]: element for element in elements if "from" in element}
        require(set(planned) == set(drawn), "rendered diagram edges differ from the expected set")
    else:
        drawn = {}
        edges = {key for key, node in ids.items() if node.get("data-relation") is not None}
        require(edges == set(planned), "native SVG relation IDs differ from the expected set")
    checked = []
    geometry = 0
    for relation in expected:
        key = relation["svg_id"]
        record = by_id[key]
        require(key in ids, f"{key}: missing SVG relation")
        for field in FIELDS:
            value = relation[field]
            require(isinstance(value, str) and value.strip() and record.get(field) == value,
                    f"{key}: evidence disagrees with expected {field}")
        for field in ("file", "locator"):
            require(relation.get(field) and relation[field] == record.get(field),
                    f"{key}: evidence source disagrees with expected {field}")
        require(relation["kind"] in STYLES.get(relation["evidence"], set()),
                f"{key}: visual relation overstates the evidence")
        source, target = relation["from"], relation["to"]
        require(source != target, f"{key}: source and target must differ")
        if mapping is not None:
            element = drawn[key]
            require(all(element.get(field) == relation[field] for field in FIELDS),
                    f"{key}: rendered relation metadata differs from the expected relation")
            panel = key.split("-edge-", 1)[0]
            audit_direction(ids, key, f"{panel}-node-{source}", f"{panel}-node-{target}", relation["kind"])
            geometry += relation["kind"] != "association"
        else:
            binding = {"from": "data-from", "to": "data-to", "kind": "data-relation",
                       "condition": "data-condition", "evidence": "data-evidence"}
            require(all(ids[key].get(attr) == relation[field] for field, attr in binding.items()),
                    f"{key}: actual SVG relationship metadata differs")
            for endpoint in ("source_svg_id", "target_svg_id"):
                require(relation[endpoint] in ids, f"{key}: missing endpoint object")
        checked.append(key)
    return {"relations_checked": checked, "rendered_directions_checked": geometry,
            "custom_svg_direction_requires_visual_review": mapping is None}
