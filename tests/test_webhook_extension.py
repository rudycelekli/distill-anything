"""Check the installed experimental extension's result and delegation contract."""
import importlib.util
import json
import unittest

from distillanything.codec import MAX_INPUT


@unittest.skipUnless(importlib.util.find_spec("distill_webhook_native"), "optional PyO3 wheel is absent")
class WebhookExtensionTest(unittest.TestCase):
    def test_extract_and_defer(self):
        from distill_webhook_native import extract

        def payload(branch):
            return json.dumps({"payload": {"pull_request": {"base": {"ref": branch}}}}).encode()

        self.assertEqual(extract(payload(" \x1cMAIN\t ")), "main")
        self.assertIsNone(extract(payload("İ")))
        self.assertIsNone(extract(payload("main")[:-1] + b',"other":{"x":0,"\\u0078":1}}'))
        self.assertIsNone(extract(payload("main")[:-1] + b',"other":1e999}'))
        self.assertIsNone(extract(b'{"payload": "\xff"}'))
        raw = payload("main")
        exact = raw + b" " * (MAX_INPUT - len(raw))
        self.assertEqual(extract(exact), "main")
        self.assertIsNone(extract(exact + b"\n"))
