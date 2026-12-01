"""Exercise publication and rollback under isolated process failures."""
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Thread
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from distillanything.codec import load, write_new


class PublicationTest(unittest.TestCase):
    def test_concurrent_publishers_expose_one_complete_result(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "artifact"

            def publish(index):
                try:
                    write_new(target, {"id": index, "blob": str(index) * 50_000})
                except FileExistsError:
                    return None
                return index

            with ThreadPoolExecutor(max_workers=8) as executor:
                completed = [i for i in executor.map(publish, range(8)) if i is not None]
            self.assertEqual(len(completed), 1)
            self.assertEqual(load(target), {"id": completed[0], "blob": str(completed[0]) * 50_000})

    def test_terminated_publisher_never_exposes_partial_artifact_and_retry_succeeds(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "artifact"
            program = """
import os
import sys
from time import sleep
from distillanything.codec import write_new

def wait_before_link(*args):
    print("READY", flush=True)
    sleep(30)

os.link = wait_before_link
write_new(sys.argv[1], {"partial": True})
"""
            with subprocess.Popen([sys.executable, "-c", program, str(target)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                try:
                    ready = Queue(maxsize=1)
                    reader = Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True)
                    reader.start()
                    self.assertEqual(ready.get(timeout=10).rstrip(b"\r\n"), b"READY")
                    self.assertFalse(target.exists())
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=5)
            self.assertFalse(target.exists())
            write_new(target, {"complete": True})
            self.assertEqual(load(target), {"complete": True})
