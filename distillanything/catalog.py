"""Discover and replay the packaged, offline workflow examples."""
from dataclasses import asdict
from contextlib import suppress
from importlib.resources import files
from pathlib import Path

from .codec import Invalid, decode, encode, write_new, write_new_bytes
from .compiler import compile_workflow, prepare_artifact
from .ir import parse
from .runtime import execute


def _recipes():
    return decode(files("distillanything").joinpath("recipes.json").read_text(encoding="utf-8"))["recipes"]


def catalog():
    return {"version": 1, "recipes": [
        {"name": recipe["name"], "summary": recipe["summary"], "cases": len(recipe["cases"])}
        for recipe in _recipes()
    ]}


def export_workflow(destination, workflow, artifact, rows, report, *, suite=None):
    destination = Path(destination)
    destination.mkdir()
    created = []
    try:
        documents = {"workflow.json": workflow.document(), "artifact.json": artifact, "checks.json": report}
        if suite is not None:
            documents["suite.json"] = suite
        for name, document in documents.items():
            path = destination / name
            write_new(path, document)
            created.append(path)
        path = destination / "inputs.jsonl"
        write_new_bytes(path, b"".join(encode(row["input"]) + b"\n" for row in rows))
        created.append(path)
    except BaseException:
        for path in created:
            with suppress(OSError):
                path.unlink()
        with suppress(OSError):
            destination.rmdir()
        raise


def try_recipe(name, output_dir=None, *, include_artifact=False):
    recipe = next((entry for entry in _recipes() if entry["name"] == name), None)
    if recipe is None:
        raise Invalid(f"unknown recipe {name!r}. Use catalog to list available recipes")
    if not recipe["cases"]:
        raise Invalid("recipe must have at least one checkable example")
    workflow = parse(recipe["workflow"])
    artifact = compile_workflow(workflow)
    runner = prepare_artifact(artifact, expected_sha256=artifact["sha256"])
    checks = []
    for row in recipe["cases"]:
        original, compiled = execute(workflow, row["input"]), runner(row["input"])
        expected = encode(row["expected"])
        matches = all(encode({"status": outcome.status, "value": outcome.value}) == expected
                      for outcome in (original, compiled))
        checks.append({"case": row["name"], "expected": row["expected"], "original": asdict(original),
                       "compiled": asdict(compiled), "matched": matches})
    passed = all(row["matched"] for row in checks)
    report = {"version": 1, "recipe": name, "status": "match" if passed else "mismatch",
              "scope": "packaged authored examples", "artifact_sha256": artifact["sha256"],
              "checks": checks}
    if passed and output_dir is not None:
        export_workflow(output_dir, workflow, artifact, recipe["cases"], report)
    if passed and include_artifact:
        report["artifact"] = artifact
    return report, 0 if passed else 4


def render_text(report):
    if "recipes" in report:
        return "".join(f'{item["name"]:<22} {item["summary"]}\n' for item in report["recipes"])
    rows = report["checks"]
    lines = [f'{report["recipe"]}  {sum(row["matched"] for row in rows)}/{len(rows)} checks matched']
    for row in rows:
        compiled = row["compiled"]
        output = encode(compiled["value"]).decode("ascii") if compiled["status"] == "ok" else compiled["status"]
        lines.append(f'  {"PASS" if row["matched"] else "FAIL"}  {row["case"]}  {output}')
    return "\n".join(lines) + "\n"
