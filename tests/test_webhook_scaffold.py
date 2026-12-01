import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from distillanything.codec import MAX_INPUT, Invalid, digest, load, write_new
from distillanything.batch import MAX_RECORD_BYTES
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.evaluate import validate_suite
from distillanything.ir import parse
from distillanything.webhook import MAX_INSPECTED_FIELDS, inspect_webhook, scaffold_webhook


SPEC = Path(__file__).resolve().parents[1] / "examples/workflows/webhook-scaffold.json"


class WebhookScaffoldTest(unittest.TestCase):
    def test_profile_reports_conflicts_after_normalization_only_when_requested(self):
        spec = {"version": 1, "name": "migration", "fields": {
            "branch": {"pointer": "/current", "aliases": ["/old", "/older"], "steps": ["strip", "lower"]},
        }, "examples": []}
        rows = (b'{"current":" MAIN ","old":"main","older":"private_value"}\n'
                b'{"current":"main","old":"private_value","older":false}\n'
                b'{"old":" OLD ","older":"old"}\n'
                b'{"current":null,"old":"valid"}\n{}\n')
        with TemporaryDirectory() as temp:
            path = Path(temp) / "spec.json"
            write_new(path, spec)
            command = [sys.executable, "-m", "distillanything", "profile-webhook", str(path)]
            basic = subprocess.run(command, input=rows, capture_output=True)
            audited = subprocess.run(command + ["--alias-conflicts"], input=rows, capture_output=True)
            self.assertEqual((basic.returncode, audited.returncode), (3, 3))
            self.assertNotIn(b"private_value", audited.stdout)
            report = json.loads(audited.stdout)
            branch = report["fields"]["branch"]
            self.assertEqual(branch["matched_by_path"], [2, 1, 0])
            self.assertEqual(branch.pop("conflicting_by_path"), [0, 1, 1])
            self.assertEqual(branch.pop("shadowed_incompatible_by_path"), [0, 0, 1])
            self.assertEqual(report, json.loads(basic.stdout))

    def test_aliases_preserve_priority_types_defaults_and_profile_coverage(self):
        from io import BytesIO

        from distillanything.webhook import profile_webhook

        spec = {"version": 1, "name": "schema_migration", "fields": {
            "branch": {"pointer": "/new/branch", "aliases": ["/old/name", "/name"], "steps": ["strip", "lower"]},
            "draft": {"pointer": "/new/draft", "aliases": ["/old/draft"], "type": "boolean", "steps": [],
                      "default": False},
            "number": {"pointer": "/new/number", "aliases": ["/old/id"], "type": "integer", "steps": []},
        }, "examples": []}
        cases = [
            ({"new": {"branch": " NEW ", "draft": True, "number": 1}, "old": {"name": "Old", "draft": False, "id": 5}},
             {"branch": "new", "draft": True, "number": 1}),
            ({"old": {"name": " Old ", "draft": True, "id": 5}, "name": "Older"},
             {"branch": "old", "draft": True, "number": 5}),
            ({"name": " Older ", "old": {"id": 5}}, {"branch": "older", "draft": False, "number": 5}),
            ({"new": {"draft": 0}, "old": {"name": "old", "draft": True, "id": 5}}, None),
            ({"new": {"branch": None}, "old": {"name": "old", "id": 5}}, None),
            ({"new": [], "old": {"name": "old", "id": 5}}, None),
            ({"new": {"branch": "new"}}, None),
        ]
        spec["examples"] = [{"id": f"case_{i}", "input": payload, "expected": label}
                            for i, (payload, label) in enumerate(cases)]
        report, code = scaffold_webhook(spec, include_artifact=True)
        self.assertEqual((report["status"], code), ("match", 0))
        runner = prepare_artifact(report["artifact"], expected_sha256=report["artifact_sha256"])
        self.assertIs(runner(json.dumps(cases[2][0])).value["draft"], False)
        log = BytesIO(b"".join(json.dumps(payload).encode() + b"\n" for payload, _ in cases))
        coverage, code = profile_webhook(spec, log)
        self.assertEqual((coverage["ready"], coverage["blocked"], code), (3, 4, 3))
        self.assertEqual(coverage["fields"]["number"]["missing"], 1)
        self.assertEqual(coverage["fields"]["draft"]["incompatible"], 2)
        self.assertEqual(coverage["fields"]["branch"]["matched_by_path"], [2, 2, 1])
        self.assertEqual(coverage["fields"]["draft"]["matched_by_path"], [1, 1])
        self.assertEqual(coverage["fields"]["number"]["matched_by_path"], [1, 4])
        for field in coverage["fields"].values():
            self.assertEqual(field["matched"], sum(field["matched_by_path"]))
        spec["fields"]["branch"]["aliases"] = ["/new/branch"]
        with self.assertRaisesRegex(Invalid, "duplicate JSON Pointer") as error:
            scaffold_webhook(spec)
        self.assertEqual(error.exception.pointer, "/fields/branch/aliases/0")

    def test_scaffold_points_to_invalid_spec_members_and_redacts_summary(self):
        key = "private~key/name"
        spec = {"version": 1, "name": "diagnostics",
                "fields": {key: {"pointer": "/flag", "steps": [], "type": "boolean"}},
                "examples": [{"id": "private_case", "input": {"flag": True}, "expected": {key: True}}]}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "spec.json"
            target = Path(temp) / "never-exported"
            command = [sys.executable, "-m", "distillanything", "scaffold-webhook", str(path),
                       "--output-dir", str(target)]
            errors = [
                ("selector", {"pointer": "/bad~escape", "steps": []}, "/fields/private~0key~1name/pointer"),
                ("selector", {"pointer": "/flag"}, "/fields/private~0key~1name/steps"),
                ("selector", {"pointer": "/flag", "steps": ["strip", "unknown"]},
                 "/fields/private~0key~1name/steps/1"),
                ("case", {"id": "private_case", "input": {}, "expected": {key: 1}},
                 "/examples/0/expected/private~0key~1name"),
                ("case", {"id": "private_case", "input": "é" * (MAX_INPUT // 2 + 1), "expected": {key: True}},
                 "/examples/0/input"),
            ]
            for part, update, pointer in errors:
                with self.subTest(pointer=pointer):
                    draft = json.loads(json.dumps(spec))
                    if part == "selector":
                        draft["fields"][key] = update
                    else:
                        draft["examples"][0] = update
                    path.write_text(json.dumps(draft), encoding="utf-8")
                    result = subprocess.run(command, capture_output=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(json.loads(result.stderr)["pointer"], pointer)
                    self.assertEqual(result.stdout, b"")
                    self.assertFalse(target.exists())
            draft = json.loads(json.dumps(spec))
            draft["fields"][key]["default"] = "private_default"
            path.write_text(json.dumps(draft), encoding="utf-8")
            summary = subprocess.run(command + ["--summary"], capture_output=True)
            self.assertEqual(summary.returncode, 2)
            self.assertNotIn("pointer", json.loads(summary.stderr))
            self.assertNotIn(b"private", summary.stderr)
            profile = subprocess.run([sys.executable, "-m", "distillanything", "profile-webhook", str(path)],
                                     input=b"", capture_output=True)
            self.assertEqual(profile.returncode, 2)
            self.assertEqual(json.loads(profile.stderr)["pointer"], "/fields/private~0key~1name/default")

            spec["examples"].append(spec["examples"][0])
            path.write_text(json.dumps(spec), encoding="utf-8")
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(json.loads(result.stderr)["pointer"], "/examples/1/id")

    def test_profile_webhook_counts_selector_outcomes_and_invalid_rows(self):
        spec = {"version": 1, "name": "profile", "examples": [],
                "fields": {
                    "flag": {"pointer": "/a~1b/0", "type": "boolean", "steps": [], "default": False},
                    "label": {"pointer": "/label", "steps": ["strip"]},
                }}
        rows = (
            b'{"a/b":[true],"label":"private value"}\r\n'
            b'{"a/b":[],"label":"another value"}\n'
            b'{"a/b":[0]}\n'
            b'{"a/b":null,"label":null}\n'
            b'{"x":0,"x":1}\n[]\n\xff\n'
            + b"x" * (MAX_RECORD_BYTES + 1) + b"\n" + b'{"label":""}'
        )
        with TemporaryDirectory() as temp:
            path = Path(temp) / "spec.json"
            write_new(path, spec)
            command = [sys.executable, "-m", "distillanything", "profile-webhook", str(path)]
            run = subprocess.run(command, input=rows, capture_output=True)
            self.assertEqual(run.returncode, 3)
            self.assertNotIn(b"private value", run.stdout)
            self.assertNotIn(b"another value", run.stdout)
            self.assertEqual(json.loads(run.stdout), {
                "version": 1, "workflow": "profile", "scope": "unlabeled selector coverage",
                "rows": 9, "invalid_inputs": 4, "ready": 3, "blocked": 2,
                "fields": {
                    "flag": {"matched": 1, "defaulted": 2, "missing": 0, "incompatible": 2},
                    "label": {"matched": 3, "defaulted": 0, "missing": 1, "incompatible": 1},
                },
            })
            log = Path(temp) / "sample.jsonl"
            log.write_bytes(b'{"label":"ready"}\n')
            self.assertEqual(subprocess.run(command + [str(log)], capture_output=True).returncode, 0)
            empty = subprocess.run(command, input=b"", capture_output=True)
            self.assertEqual(empty.returncode, 3)
            self.assertEqual(json.loads(empty.stdout)["rows"], 0)

    def test_inspect_webhook_selectors_round_trip_through_scaffold(self):
        payload = {"a/b": {"~key": ["private value", False, 0, 1.25, None]}, "": "another value",
                   "é": True, "empty": {}, "long" * 40: {"skip": 1}}
        with TemporaryDirectory() as temp:
            source = Path(temp) / "sample.json"
            write_new(source, payload)
            command = [sys.executable, "-m", "distillanything", "inspect-webhook", str(source)]
            run = subprocess.run(command, check=True, capture_output=True)
            self.assertNotIn(b"private value", run.stdout)
            self.assertNotIn(b"another value", run.stdout)
            selectors = [
                {"pointer": "/", "type": "text"},
                {"pointer": "/a~1b/~0key/0", "type": "text"},
                {"pointer": "/a~1b/~0key/1", "type": "boolean"},
                {"pointer": "/a~1b/~0key/2", "type": "integer"},
                {"pointer": "/é", "type": "boolean"},
            ]
            self.assertEqual(json.loads(run.stdout), {"version": 1, "fields": selectors, "truncated": False})
            expected = dict(zip("abcde", ["another value", "private value", False, 0, True], strict=True))
            spec = {
                "version": 1, "name": "discovered",
                "fields": {key: {**selector, "steps": []} for key, selector in zip(expected, selectors, strict=True)},
                "examples": [{"id": "sample", "input": payload, "expected": expected}],
            }
            self.assertEqual(scaffold_webhook(spec)[1], 0)
            for raw in (b"[]", b'{"x":1,"x":2}', b"\xff", b" " * (MAX_INPUT + 1)):
                source.write_bytes(raw)
                denied = subprocess.run(command, capture_output=True)
                self.assertEqual(denied.returncode, 2)
                self.assertEqual(denied.stdout, b"")

    def test_inspect_webhook_reports_truncation_only_when_fields_remain(self):
        for count, truncated in ((MAX_INSPECTED_FIELDS, False), (MAX_INSPECTED_FIELDS + 1, True)):
            report = inspect_webhook(json.dumps({"array": [False] * count}))
            self.assertEqual(len(report["fields"]), MAX_INSPECTED_FIELDS)
            self.assertEqual(report["fields"][-1], {"pointer": f"/array/{MAX_INSPECTED_FIELDS - 1}", "type": "boolean"})
            self.assertIs(report["truncated"], truncated)

    def test_exported_suite_detects_regressions_to_a_recompiled_workflow(self):
        with TemporaryDirectory() as temp:
            bundle = Path(temp) / "export"
            scaffold_webhook(load(SPEC), bundle)
            suite = bundle / "suite.json"
            suite_pin = digest(load(suite))
            artifact = bundle / "artifact.json"
            command = [sys.executable, "-m", "distillanything", "check-suite"]
            original = subprocess.run(command + [str(artifact), str(suite), "--suite-sha256", suite_pin],
                                      check=True, capture_output=True)
            report = json.loads(original.stdout)
            self.assertEqual(report["matched"], 3)
            self.assertEqual(report["checks"][-1],
                             {"case": "invalid_label", "status": "inconclusive", "matched": True, "fallback": False})
            self.assertEqual(report["suite_sha256"], suite_pin)

            edited = load(bundle / "workflow.json")
            normalization = next(node for node in edited["nodes"] if node["op"] == "string_steps")
            normalization["config"].remove("lower")
            replacement = bundle / "edited.artifact.json"
            write_new(replacement, compile_workflow(parse(edited)))
            failed = subprocess.run(command + [str(replacement), str(suite)], capture_output=True)
            self.assertEqual(failed.returncode, 4)
            self.assertEqual(json.loads(failed.stdout)["checks"][0],
                             {"case": "labeled_issue", "status": "ok", "matched": False, "fallback": False})
            self.assertNotIn(b"BUG", failed.stdout)
            self.assertEqual(load(artifact)["sha256"], report["artifact_sha256"])
            summary = subprocess.run(command + [str(replacement), str(suite), "--summary"], capture_output=True)
            self.assertEqual(summary.returncode, 4)
            self.assertEqual(json.loads(summary.stdout), {
                "version": 1, "scope": "exact checks on supplied labels", "status": "mismatch",
                "examples": 3, "matched_outputs": 1, "matched_refusals": 1,
            })

            denied = subprocess.run(command + [str(artifact), str(suite), "--suite-sha256", "0" * 64],
                                    capture_output=True)
            self.assertEqual(denied.returncode, 2)
            self.assertFalse(denied.stdout)

    def test_cli_checks_and_exports_a_replayable_workflow(self):
        with TemporaryDirectory() as temp:
            target = Path(temp) / "export"
            run = subprocess.run([sys.executable, "-m", "distillanything", "scaffold-webhook",
                                  str(SPEC), "--output-dir", str(target)], capture_output=True, check=True)
            report = json.loads(run.stdout)
            self.assertEqual(report, load(target / "checks.json"))
            self.assertEqual(report["status"], "match")
            suite = load(target / "suite.json")
            validate_suite(suite, "issue_webhook")
            self.assertEqual({case["split"] for case in suite["cases"]}, {"development"})
            runner = prepare_artifact(load(target / "artifact.json"), expected_sha256=report["artifact_sha256"])
            results = [runner(json.loads(line)) for line in (target / "inputs.jsonl").read_bytes().splitlines()]
            self.assertEqual([item.status for item in results], ["ok", "ok", "inconclusive"])
            self.assertEqual(results[0].value, {"label": "bug", "repository": "acme/widgets"})
            self.assertEqual(results[1].value, {"label": "unlabeled", "repository": "acme/widgets"})
            self.assertEqual(load(target / "workflow.json")["name"], "issue_webhook")
            with self.assertRaises(FileExistsError):
                scaffold_webhook(load(SPEC), target)
            self.assertEqual(load(target / "checks.json"), report)

    def test_mismatch_blocks_export_and_reports_each_runtime_without_values(self):
        spec = load(SPEC)
        spec["examples"][0]["expected"]["label"] = "private-value"
        with TemporaryDirectory() as temp:
            source, target = Path(temp) / "spec.json", Path(temp) / "export"
            write_new(source, spec)
            run = subprocess.run([sys.executable, "-m", "distillanything", "scaffold-webhook",
                                  str(source), "--output-dir", str(target)], capture_output=True)
            self.assertEqual(run.returncode, 4, run.stderr)
            self.assertFalse(target.exists())
            self.assertNotIn(b"private-value", run.stdout)
            failed = json.loads(run.stdout)["checks"][0]
            self.assertEqual(failed["compiled"], {"status": "ok", "matched": False, "different_fields": ["label"]})
            self.assertEqual(failed["original"], failed["compiled"])

    def test_summary_redacts_user_controlled_fields_and_preserves_exit_status(self):
        spec = load(SPEC)
        spec["name"] = "private_workflow"
        spec["examples"][0]["id"] = "private_case"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source, target = root / "spec.json", root / "export"
            write_new(source, spec)
            command = [sys.executable, "-m", "distillanything", "scaffold-webhook", str(source), "--summary"]
            run = subprocess.run(command + ["--output-dir", str(target)], capture_output=True, check=True)
            self.assertEqual(json.loads(run.stdout),
                             {"version": 1, "scope": "caller-supplied development examples", "status": "match",
                              "examples": 3, "matched": 3, "matched_outputs": 2, "matched_refusals": 1})
            self.assertEqual(load(target / "checks.json")["workflow"], "private_workflow")
            spec["examples"][0]["expected"]["label"] = "private_value"
            wrong = root / "wrong.json"
            write_new(wrong, spec)
            run = subprocess.run(command[:4] + [str(wrong), "--summary"], capture_output=True)
            self.assertEqual(run.returncode, 4)
            self.assertEqual(json.loads(run.stdout),
                             {"version": 1, "scope": "caller-supplied development examples", "status": "mismatch",
                              "examples": 3, "matched": 2, "matched_outputs": 1, "matched_refusals": 1})

    def test_raw_payloads_and_escaped_paths(self):
        spec = {"version": 1, "name": "escaped", "fields": {"tag": {"pointer": "/a~1b/~0", "steps": ["nfc"]}},
                "examples": [
                    {"id": "good", "input": {"a/b": {"~": "e\u0301"}}, "expected": {"tag": "é"}},
                    {"id": "duplicate", "input": '{"a/b": {"~": "x", "~": "y"}}', "expected": None},
                ]}
        self.assertEqual(scaffold_webhook(spec)[1], 0)
        spec["fields"]["tag"]["pointer"] = "/a~2b"
        with self.assertRaisesRegex(Invalid, "invalid JSON Pointer"):
            scaffold_webhook(spec)

    def test_defaults_are_validated_and_normalized(self):
        spec = load(SPEC)
        spec["fields"]["label"]["default"] = "  UNLABELED  "
        self.assertEqual(scaffold_webhook(spec)[1], 0)
        spec["fields"]["label"]["default"] = None
        with self.assertRaisesRegex(Invalid, "invalid text default"):
            scaffold_webhook(spec)

    def test_init_webhook_rejects_missing_unsupported_and_ambiguous_draft_selections(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            sample = root / "sample.json"
            sample.write_text('{"a":1,"b":null,"c":true}', encoding="utf-8")
            target = root / "draft.json"
            command = [sys.executable, "-m", "distillanything", "init-webhook", "-o", str(target)]
            for args, pointer in (
                (["--sample", str(sample)], None),
                (["--field", "out", "/a"], None),
                (["--sample", str(sample), "--field", "out", "/missing"], "/fields/out/pointer"),
                (["--sample", str(sample), "--field", "out", "/b"], "/fields/out/pointer"),
                (["--sample", str(sample), "--field", "out", "/a", "--field", "out", "/c"], "/fields/out"),
            ):
                with self.subTest(args=args):
                    result = subprocess.run(command + args, capture_output=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(json.loads(result.stderr).get("pointer"), pointer)
                    self.assertFalse(target.exists())

    def test_typed_fields_preserve_values_and_refuse_coercion(self):
        with TemporaryDirectory() as temp:
            template = Path(temp) / "typed-spec.json"
            command = [sys.executable, "-m", "distillanything", "init-webhook", "-o", str(template)]
            subprocess.run(command, check=True, capture_output=True)
            spec = load(template)
            written = template.read_bytes()
            self.assertIn(b'\n  "fields"', written)
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
            self.assertEqual(template.read_bytes(), written)
            target = Path(temp) / "typed"
            report, code = scaffold_webhook(spec, target)
            self.assertEqual((report["status"], code), ("match", 0))
            artifact = load(target / "artifact.json")
            runner = prepare_artifact(artifact, expected_sha256=report["artifact_sha256"])
            self.assertEqual(runner('{"number":42,"pull_request":{"draft":false,"base":{"ref":"main"}}}').value,
                             {"base_branch": "main", "number": 42, "draft": False})
            for number, draft in (("true", "false"), ("42.0", "false"), ('"42"', "false"), ("42", "0"), ("42", "null")):
                payload = '{"number":%s,"pull_request":{"draft":%s,"base":{"ref":"main"}}}' % (number, draft)
                with self.subTest(payload=payload):
                    self.assertEqual(runner(payload).status, "inconclusive")
        spec["examples"][0]["expected"]["number"] = True
        with self.assertRaisesRegex(Invalid, "declared types"):
            scaffold_webhook(spec)
        spec["fields"]["draft"]["steps"] = ["strip"]
        with self.assertRaisesRegex(Invalid, "require a text selector"):
            scaffold_webhook(spec)

    def test_typed_defaults_cover_absent_keys_and_array_positions(self):
        spec = {
            "version": 1, "name": "typed_defaults",
            "fields": {
                "number": {"pointer": "/numbers/0", "type": "integer", "steps": [], "default": 0},
                "draft": {"pointer": "/draft", "type": "boolean", "steps": [], "default": False},
            },
            "examples": [
                {"id": "missing", "input": {"numbers": []}, "expected": {"number": 0, "draft": False}},
                {"id": "present", "input": {"numbers": [-2], "draft": True}, "expected": {"number": -2, "draft": True}},
                {"id": "null", "input": {"draft": None}, "expected": None},
                {"id": "wrong_draft", "input": {"draft": 0}, "expected": None},
                {"id": "wrong_number", "input": {"numbers": [False]}, "expected": None},
                {"id": "bad_path", "input": {"numbers": 0}, "expected": None},
            ],
        }
        with TemporaryDirectory() as temp:
            bundle = Path(temp) / "bundle"
            report, code = scaffold_webhook(spec, bundle)
            self.assertEqual((report["status"], code), ("match", 0))
            source = Path(temp) / "events.jsonl"
            source.write_bytes(b'{"numbers":[]}\n{"numbers":[-2],"draft":true}\n')
            run = subprocess.run([sys.executable, "-m", "distillanything", "run-batch",
                                  str(bundle / "artifact.json"), str(source), "--input-format", "raw"],
                                 capture_output=True, check=True)
            self.assertEqual([json.loads(line)["value"] for line in run.stdout.splitlines()],
                             [{"number": 0, "draft": False}, {"number": -2, "draft": True}])

        for key, bad in (("number", False), ("number", 2.0), ("number", 10**128), ("draft", 0)):
            with self.subTest(key=key, default=bad):
                selector = spec["fields"][key]
                valid = selector["default"]
                selector["default"] = bad
                with self.assertRaisesRegex(Invalid, "invalid .* default"):
                    scaffold_webhook(spec)
                selector["default"] = valid
