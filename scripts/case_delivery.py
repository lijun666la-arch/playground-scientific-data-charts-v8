"""Record task expectations and gate final delivery using original materials."""
import argparse
import hashlib
import json
import sys
from tempfile import NamedTemporaryFile
from pathlib import Path
from xml.etree import ElementTree as ET

from check_figure import run_checks
from edit_svg import apply_edits
from verify_case import in_output, read_json, verify_contract


ROUTES = ("chart", "diagram", "edit")
PREVIEW_TYPES = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".webp"}
MANDATORY = {"chart": {"charts", "annotations", "provenance", "exports"},
             "diagram": {"annotations", "provenance", "exports"},
             "edit": {"provenance", "exports"}}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def output_name(value):
    name = Path(value)
    require(not name.is_absolute() and ".." not in name.parts and name.as_posix() == value
            and value not in ("", ".", "result.json"), f"invalid deliverable path: {value}")
    return value


def write_json(path, value):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            json.dump(value, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def anchor(work_order, path):
    return (work_order.parent / path).resolve()


def prepare(args):
    case_path, task = args.case.resolve(), args.task.resolve()
    order_path = args.work_order.resolve()
    case, order = read_json(case_path), read_json(order_path)
    require("case_id" in case and "output_contract" in case, "case must have case_id and output_contract")
    require(order.get("case_id") == case["case_id"], "work order case_id differs")
    branches = order["branches"]
    require(branches and len(branches) == len(set(branches)) and set(branches) <= set(ROUTES),
            "choose the case branches chart, diagram or edit")
    required = order["required_files"]
    require(required and len(required) == len(set(required)), "list the exact required output filenames")
    for name in required:
        output_name(name)
    sources = [case_path, task]
    sources += [anchor(order_path, item) for item in order["source_files"]]
    require(len(sources) > 2 and len(sources) == len(set(sources)) and all(p.is_file() for p in sources),
            "list distinct original input materials")
    evidence = order["acceptance"]
    require(evidence and all(nonempty(item.get("requirement")) and nonempty(item.get("locator"))
                             for item in evidence), "record original acceptance conditions and source locators")
    plan = {"case_id": case["case_id"], "contract": case["output_contract"],
            "case_file": str(case_path), "branch_order": branches, "required_files": required,
            "sources": {str(path): digest(path) for path in sources}, "acceptance": evidence}
    output = args.output.resolve()
    report = args.record.resolve()
    require(report not in set(sources) | {order_path, output / "result.json"}, "record would overwrite a case input")
    if args.partial:
        partial = read_json(args.partial)
        require(partial.get("status") in {"partial", "in_progress"},
                "only a genuine partial or in-progress result may be seeded")
        verify_contract(case, partial, read_json(args.schema) if args.schema else None)
        output.mkdir(parents=True, exist_ok=True)
        path = output / "result.json"
        require(not path.exists(), "an existing result.json must be preserved")
        write_json(path, partial)
    write_json(report, plan)
    print("Prepared " + ", ".join(branches) + f" with {len(required)} required files")


def verify_edits(root, plan_path, plan, prepared):
    checked = []
    for edit in plan.get("edits", []):
        original = anchor(plan_path, edit["original"])
        require(str(original) in prepared["sources"], "edit original must be a prepared source")
        edited = in_output(root, edit["edited"])
        operations = read_json(anchor(plan_path, edit["changes"]))
        expected = apply_edits(original.read_bytes(), operations)
        actual = edited.read_bytes()
        require(ET.canonicalize(xml_data=expected, with_comments=True) ==
                ET.canonicalize(xml_data=actual, with_comments=True),
                f"{edit['edited']}: actual SVG differs from the allowed edits")
        checked.append({"path": edit["edited"], "operations": len(operations), "sha256": digest(edited)})
    return checked


def read_reviews(root, review_path, expected_paths, case_id):
    review = read_json(review_path)
    require(review.get("case_id") == case_id, "visual review case_id differs")
    seen = set()
    for item in review["previews"]:
        path = in_output(root, item["path"])
        require(path.suffix.lower() in PREVIEW_TYPES and item["sha256"] == digest(path),
                f"{item['path']}: review belongs to a different render")
        require(item["path"] not in seen and item.get("status") == "pass"
                and nonempty(item.get("observation")), f"{item['path']}: no passing visual observation")
        seen.add(item["path"])
    require(expected_paths and expected_paths <= seen, "visual review missing required preview")
    return review["previews"]


def resolve_pointer(obj, pointer):
    require(isinstance(pointer, str) and pointer.startswith("/"), "result_paths needs a JSON pointer")
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, list):
            require(key.isascii() and key.isdecimal(), f"{pointer}: invalid array index")
            key = int(key)
        obj = obj[key]
    return obj


def check_result_paths(root, candidate, plan, declared, required, report_path):
    """Tie result paths to the manifest and report written by this invocation."""
    artifacts = candidate.get("artifacts")
    rules = plan.get("result_paths", [])
    references = []
    if isinstance(artifacts, list) and all(isinstance(value, str) for value in artifacts):
        references.append(("/artifacts", "artifact"))
    checks = candidate.get("checks")
    if isinstance(checks, str) and (checks.endswith(".json") or "/" in checks):
        references.append(("/checks", "report"))
    references.extend((rule["pointer"], rule["kind"]) for rule in rules)
    checked_artifacts = set()
    for pointer, kind in dict.fromkeys(references):
        require(kind in {"artifact", "report"}, f"{pointer}: unsupported result path kind")
        value = resolve_pointer(candidate, pointer)
        names = value if isinstance(value, list) else [value]
        require(names and all(isinstance(name, str) for name in names), f"{pointer}: expected output paths")
        for name in names:
            output_name(name)
            if kind == "artifact":
                if (root / name).resolve() != report_path:
                    in_output(root, name)
                    require(name in declared, f"{pointer}: unverified artifact {name}")
                checked_artifacts.add(name)
            else:
                require(report_path.is_relative_to(root) and (root / name).resolve() == report_path,
                        f"{pointer}: report link must refer to this delivery report")
    if any(kind == "artifact" for _, kind in references):
        require(set(required) <= checked_artifacts, "result.json omits task-required artifact paths")
    return sorted(checked_artifacts)


def finish(args):
    root, plan_path = args.output.resolve(), args.plan.resolve()
    prepared, plan = read_json(args.prepared), read_json(plan_path)
    checks_report = args.report.resolve()
    result_path = root / "result.json"
    exports = plan["checks"]["exports"]
    manifest_path = anchor(plan_path, exports["manifest"])
    manifest = read_json(manifest_path)
    declared = {item["path"] for item in manifest}
    protected = {args.candidate.resolve(), plan_path, args.prepared.resolve(),
                 args.review.resolve(), manifest_path, *(Path(p) for p in prepared["sources"]),
                 *((root / name).resolve() for name in declared),
                 *((root / plan[k]).resolve() for k in ("svg", "map", "spec") if k in plan),
                 *(anchor(plan_path, e["changes"]) for e in plan.get("edits", []))}
    require(checks_report not in protected | {result_path} and result_path not in protected,
            "delivery report would overwrite an input or deliverable")
    require(not result_path.is_symlink(), "result.json must be a regular case deliverable")
    for name, old_hash in prepared["sources"].items():
        require(digest(Path(name)) == old_hash, f"input source changed after preparation: {name}")
    require(plan.get("case_id") == prepared["case_id"], "checklist case_id differs")
    case = read_json(Path(prepared["case_file"]))
    candidate = read_json(args.candidate)
    verified_contract = verify_contract(case, candidate, read_json(args.schema) if args.schema else None)
    require(set(prepared["required_files"]) <= declared, "artifact manifest omits a task-required file")
    must_check = set().union(*(MANDATORY[k] for k in prepared["branch_order"]))
    report = {"case_id": case["case_id"], "checks": run_checks(root, plan_path, plan),
              "result_contract": verified_contract, "status": "partial"}
    failed = [key for key, value in report["checks"].items() if value["status"] == "fail"
              or (key in must_check and value["status"] != "pass")]
    try:
        require(not failed, "checks unresolved: " + ", ".join(failed))
        report["result_artifact_links"] = check_result_paths(root, candidate, plan, declared,
                                                              prepared["required_files"], checks_report)
        report["edit_checks"] = verify_edits(root, plan_path, plan, prepared)
        if "edit" in prepared["branch_order"]:
            require(report["edit_checks"], "an edit case requires a before/after SVG comparison")
        previews = {item["path"] for item in manifest if Path(item["path"]).suffix.lower() in PREVIEW_TYPES}
        report["visual_review"] = read_reviews(root, args.review, previews, case["case_id"])
    except (OSError, KeyError, IndexError, TypeError, ValueError, ET.ParseError) as error:
        report["reason"] = str(error)
        write_json(checks_report, report)
        raise
    report["status"] = "passed"
    write_json(checks_report, report)
    write_json(result_path, candidate)
    print("Published contract-valid result after checks and recorded visual review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("prepare")
    done = commands.add_parser("finish")
    for p in (start, done):
        p.add_argument("--output", required=True, type=Path)
        p.add_argument("--schema", type=Path)
    for name in ("case", "task", "work-order", "record"):
        start.add_argument("--" + name, type=Path, required=True)
    start.add_argument("--partial", type=Path)
    for name in ("prepared", "plan", "candidate", "review", "report"):
        done.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    (prepare if args.command == "prepare" else finish)(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, IndexError, TypeError, ValueError, ET.ParseError) as error:
        sys.exit(f"Case delivery failed: {error}")
