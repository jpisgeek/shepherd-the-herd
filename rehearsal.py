#!/usr/bin/env python3
"""Local-only Git rehearsal. No Windows, hypervisor, network, or agent setup."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

DIGEST = "0123456789abcdef" * 4
BASELINE = {
    "fixture_only": True,
    "base_wim_sha256": DIGEST,
    "hyperv": {"firmware": "uefi", "disk": "vhdx", "generation": 2},
    "kvm": {"firmware": "uefi", "disk": "qcow2", "controller": "virtio-scsi",
            "winpe_storage_driver": "vioscsi.inf", "offline_guest_storage_driver": None},
}
FIX = json.loads(json.dumps(BASELINE))
FIX["kvm"]["offline_guest_storage_driver"] = "vioscsi.inf"
DESTINATION = "disposable local main only"


def git(repo, *args):
    env = os.environ.copy()
    # Do not inherit repository selectors, tracing, or configuration overrides.
    for key in list(env):
        if key.startswith("GIT_"):
            del env[key]
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", f"core.hooksPath={os.devnull}", *args],
        env=env, text=True, stderr=subprocess.PIPE,
    ).strip()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def commit(repo, msg, *files):
    git(repo, "add", "--", *files)
    git(repo, "commit", "-qm", msg)
    return git(repo, "rev-parse", "HEAD")


def open_run(root):
    state = load(root / "rehearsal.json")
    if state.get("type") != "shepherd-no-vm-v1":
        raise ValueError("Not a rehearsal workspace.")
    image, exchange = root / "image", root / "agent-exchange"
    for repo in (image, exchange):
        if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo or git(repo, "remote"):
            raise ValueError("Expected disposable local repos without remotes.")
    return image, exchange, state["base"]


def init():
    root = Path(tempfile.mkdtemp(prefix="shepherd-rehearsal-")).resolve()
    image, exchange = (root / "image"), (root / "agent-exchange")
    for repo in (image, exchange):
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main", "--template=")
        git(repo, "config", "user.name", "Shepherd rehearsal")
        git(repo, "config", "user.email", "rehearsal@example.invalid")
    save(image / "bundle.json", BASELINE)
    base = commit(image, "Seed synthetic manifest", "bundle.json")
    git(image, "worktree", "add", "-qb", "demo/image", str(root / "worker"), base)
    save(root / "rehearsal.json", {"type": "shepherd-no-vm-v1", "base": base})
    save(exchange / "brief.json", {"base": base, "scope": "bundle.json: KVM guest storage driver only",
                                   "destination": DESTINATION, "fixture_only": True})
    save(exchange / "lease.json", {"owner": "capture-worker", "path": "bundle.json", "state": "assigned"})
    commit(exchange, "Record brief and worker lease", "brief.json", "lease.json")
    print(root)


def check(image, base, candidate):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", candidate):
        raise ValueError("Supply a full commit ID, not a moving branch or abbreviated SHA.")
    if git(image, "rev-parse", "--verify", candidate + "^{commit}") != candidate:
        raise ValueError("ID must name the exact commit object.")
    git(image, "merge-base", "--is-ancestor", base, candidate)
    if git(image, "diff", "--no-ext-diff", "--name-only", base, candidate) not in ("", "bundle.json"):
        return False, "Candidate changed files outside bundle.json."
    entry = git(image, "ls-tree", candidate, "--", "bundle.json")
    if not entry.startswith("100644 blob "):
        return False, "Expected a regular, non-executable manifest."
    try:
        manifest = json.loads(git(image, "show", f"{candidate}:bundle.json"))
    except ValueError:
        return False, "Manifest is not valid JSON."
    if manifest == BASELINE:
        return False, "Offline guest vioscsi.inf is missing."
    if manifest != FIX:
        return False, "Manifest differs beyond the one approved profile field."
    return True, "Scoped manifest matches; no boot or deployment was tested."


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("init", "review", "fix", "record", "integrate"))
    cli.add_argument("root", nargs="?", type=Path)
    cli.add_argument("candidate", nargs="?")
    cli.add_argument("--approve", metavar="FULL_SHA", help="Explicit operator approval for disposable local main")
    args = cli.parse_args()
    if args.action == "init":
        init()
        return 0
    if args.root is None:
        cli.error("Rehearsal root is required")
    root = args.root.resolve()
    image, exchange, base = open_run(root)
    if args.action == "fix":
        worker = root / "worker"
        if git(worker, "status", "--porcelain") or git(worker, "rev-parse", "HEAD") != base:
            raise ValueError("Expected a clean worker worktree at the seed commit.")
        save(worker / "bundle.json", FIX)
        print(commit(worker, "Stage the offline guest driver in the fixture", "bundle.json"))
        return 0
    if args.candidate is None:
        cli.error("Exact candidate commit ID is required")
    candidate = args.candidate
    ok, reason = check(image, base, candidate)
    if args.action == "review":
        print(f"{'PASS' if ok else 'FAIL'} {candidate}: {reason}")
        return 0 if ok else 1
    receipt = f"reviews/{candidate}.json"
    expected = {"verdict": "PASS" if ok else "FAIL", "candidate": candidate,
                "base": base, "finding": reason, "fixture_only": True}
    if args.action == "record":
        if (exchange / receipt).exists():
            raise ValueError("Verdict already recorded.")
        save(exchange / receipt, expected)
        commit(exchange, "Record exact candidate verdict", receipt)
        print(f"Recorded {expected['verdict']} for {candidate}")
        return 0
    if not ok or not args.approve or args.approve != candidate:
        raise ValueError("A fresh PASS and an explicit approval of the exact candidate are both required.")
    recorded = json.loads(git(exchange, "show", f"HEAD:{receipt}"))
    if recorded != expected:
        raise ValueError("Committed reviewer verdict does not match.")
    if git(image, "symbolic-ref", "--short", "HEAD") != "main" or git(image, "status", "--porcelain"):
        raise ValueError("Expected clean disposable local main.")
    if git(image, "rev-parse", "HEAD") != base:
        raise ValueError("Local main moved since the brief.")
    save(exchange / "approval.json", {"candidate": candidate, "destination": DESTINATION})
    commit(exchange, "Record operator approval", "approval.json")
    git(image, "merge", "--ff-only", candidate)
    if git(image, "rev-parse", "HEAD") != candidate:
        raise ValueError("Integrated commit does not match approval.")
    save(exchange / "closeout.json", {"observed_head": candidate, "destination": DESTINATION})
    save(exchange / "lease.json", {"owner": "capture-worker", "path": "bundle.json", "state": "closed"})
    commit(exchange, "Close local rehearsal", "closeout.json", "lease.json")
    print(f"Integrated {candidate} into disposable local main.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Rehearsal stopped: {error}")
