import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from rehearsal import git, load


class RehearsalTests(unittest.TestCase):
    def call(self, *args, rc=0):
        run = subprocess.run([sys.executable, "rehearsal.py", *map(str, args)],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, rc, run.stdout + run.stderr)
        return (run.stdout + run.stderr).strip()

    def setUp(self):
        self.root = Path(self.call("init"))
        self.addCleanup(shutil.rmtree, self.root)
        self.image, self.worker = self.root / "image", self.root / "worker"
        self.exchange = self.root / "agent-exchange"
        self.base = git(self.image, "rev-parse", "HEAD")

    def fix(self):
        return self.call("fix", self.root)

    def record(self, candidate):
        return self.call("record", self.root, candidate)

    def test_complete_run(self):
        self.assertIn("Offline guest", self.call("review", self.root, self.base, rc=1))
        self.assertIn("Recorded FAIL", self.record(self.base))
        candidate = self.fix()
        self.assertIn("PASS", self.call("review", self.root, candidate))
        self.assertIn("Recorded PASS", self.record(candidate))
        self.call("integrate", self.root, candidate, "--approve", candidate)
        self.assertEqual(git(self.image, "rev-parse", "HEAD"), candidate)
        self.assertEqual(load(self.exchange / "closeout.json")["observed_head"], candidate)
        self.assertEqual(load(self.exchange / "lease.json")["state"], "closed")

    def test_missing_verdict_or_approval(self):
        candidate = self.fix()
        self.call("integrate", self.root, candidate, "--approve", candidate, rc=1)
        self.record(candidate)
        self.call("integrate", self.root, candidate, rc=1)
        self.call("integrate", self.root, candidate, "--approve", self.base, rc=1)
        self.assertEqual(git(self.image, "rev-parse", "HEAD"), self.base)

    def test_late_worker_tip_does_not_inherit_approval(self):
        candidate = self.fix()
        self.record(candidate)
        # Change commit identity without changing the manifest; a fresh check alone passes.
        git(self.worker, "commit", "--allow-empty", "-qm", "Late unreviewed worker commit")
        late = git(self.worker, "rev-parse", "HEAD")
        self.assertIn("PASS", self.call("review", self.root, late))
        self.call("integrate", self.root, late, "--approve", candidate, rc=1)
        self.call("integrate", self.root, late, "--approve", late, rc=1)
        self.call("integrate", self.root, "demo/image", "--approve", candidate, rc=1)
        self.assertEqual(git(self.image, "rev-parse", "HEAD"), self.base)
        self.call("integrate", self.root, candidate, "--approve", candidate)
        self.assertEqual(git(self.image, "rev-parse", "HEAD"), candidate)
        self.assertNotEqual(git(self.worker, "rev-parse", "HEAD"), candidate)

    def test_dirty_and_moved_main_are_refused(self):
        candidate = self.fix()
        self.record(candidate)
        scratch = self.image / "scratch"
        scratch.write_text("local edit")
        self.call("integrate", self.root, candidate, "--approve", candidate, rc=1)
        scratch.unlink()
        git(self.image, "commit", "--allow-empty", "-qm", "Main changed")
        moved = git(self.image, "rev-parse", "HEAD")
        self.call("integrate", self.root, candidate, "--approve", candidate, rc=1)
        self.assertEqual(git(self.image, "rev-parse", "HEAD"), moved)

    def test_out_of_scope_edits_and_malformed_manifest(self):
        self.fix()
        path = self.worker / "bundle.json"
        data = load(path)
        data["base_wim_sha256"] = "f" * 64
        path.write_text(json.dumps(data))
        git(self.worker, "commit", "-qam", "Changed base digest")
        self.assertIn("beyond", self.call("review", self.root,
                      git(self.worker, "rev-parse", "HEAD"), rc=1))
        path.write_text("not JSON")
        git(self.worker, "commit", "-qam", "Malformed JSON")
        self.assertIn("not valid JSON", self.call("review", self.root,
                      git(self.worker, "rev-parse", "HEAD"), rc=1))
        (self.worker / "extra").touch()
        git(self.worker, "add", "extra")
        git(self.worker, "commit", "-qm", "Extra file")
        self.assertIn("outside bundle.json", self.call("review", self.root,
                      git(self.worker, "rev-parse", "HEAD"), rc=1))


if __name__ == "__main__":
    unittest.main()
