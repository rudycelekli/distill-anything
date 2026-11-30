import unittest
from copy import deepcopy
from itertools import combinations

from distillanything.codec import Invalid, digest
from distillanything.compiler import PASSES, compile_plan, compile_workflow
from distillanything.runtime import capture, execute
from examples.benchmark import workflow


class ArtifactLineageTest(unittest.TestCase):
    def setUp(self):
        self.workflow = workflow("sample")
        self.input = "  example\r\n "
        self.trace = capture(self.workflow, self.input)
        self.artifact = compile_workflow(self.workflow, self.trace)

    def test_all_pass_subsets_replay_with_unchanged_v1_shape(self):
        for count in range(len(PASSES) + 1):
            for passes in combinations(PASSES, count):
                with self.subTest(passes=passes):
                    artifact = compile_workflow(self.workflow, self.trace, passes)
                    result = compile_plan(artifact, expected_sha256=artifact["sha256"])[0]
                    self.assertEqual(execute(result, self.input).value, "example")
                    self.assertEqual(artifact["manifest"]["version"], 1)

    def test_rehashed_candidate_and_last_pass_do_not_bypass_replay(self):
        altered = deepcopy(self.artifact)
        manifest = altered["manifest"]
        output = manifest["candidate"]["nodes"][-1]
        output["config"] = ["lower"]
        manifest["candidate_sha256"] = digest(manifest["candidate"])
        manifest["passes"][-1]["after"] = manifest["candidate_sha256"]
        altered["sha256"] = digest(manifest)
        with self.assertRaisesRegex(Invalid, "replayed compiler pass lineage"):
            compile_plan(altered)

    def test_rehashed_pass_shape_order_and_counts_are_checked(self):
        mutations = (
            lambda reports: reports[0].update(before="5" * 64),
            lambda reports: reports[0].update(nodes_before=3.0),
            lambda reports: reports[0].update(verdict="pass"),
            lambda reports: reports[0].update(after="5" * 64),
            lambda reports: reports.insert(0, reports[0]),
            lambda reports: reports.reverse(),
            lambda reports: reports.clear(),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                altered = deepcopy(self.artifact)
                mutate(altered["manifest"]["passes"])
                altered["sha256"] = digest(altered["manifest"])
                with self.assertRaises(Invalid):
                    compile_plan(altered)

    def test_expected_sha256_is_separate_from_lineage(self):
        different = compile_workflow(self.workflow, self.trace, PASSES[:-1])
        compile_plan(different)
        with self.assertRaisesRegex(Invalid, "expected SHA-256"):
            compile_plan(different, expected_sha256=self.artifact["sha256"])
        with self.assertRaisesRegex(Invalid, "expected SHA-256"):
            compile_plan(different, expected_sha256="")

    def test_trace_commitment_presence_and_form(self):
        for bad_hash in (None, 7, "z" * 64):
            with self.subTest(bad_hash=bad_hash):
                altered = deepcopy(self.artifact)
                altered["manifest"]["trace_sha256"] = bad_hash
                altered["sha256"] = digest(altered["manifest"])
                with self.assertRaisesRegex(Invalid, "requires a trace commitment"):
                    compile_plan(altered)
        altered = compile_workflow(self.workflow, self.trace, ())
        altered["manifest"]["trace_sha256"] = digest(self.trace)
        altered["sha256"] = digest(altered["manifest"])
        with self.assertRaisesRegex(Invalid, "no corresponding extraction"):
            compile_plan(altered)

    def test_raw_trace_can_be_verified_against_artifact(self):
        compile_plan(self.artifact, trace=self.trace)
        altered_trace = deepcopy(self.trace)
        altered_trace["events"].pop()
        with self.assertRaisesRegex(Invalid, "trace does not match artifact commitment"):
            compile_plan(self.artifact, trace=altered_trace)
        altered = deepcopy(self.artifact)
        altered["manifest"]["trace_sha256"] = digest(altered_trace)
        altered["sha256"] = digest(altered["manifest"])
        with self.assertRaisesRegex(Invalid, "complete matching successful trace"):
            compile_plan(altered, trace=altered_trace)


if __name__ == "__main__":
    unittest.main()
