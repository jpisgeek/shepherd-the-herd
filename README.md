# How to Shepherd the Herd

A runnable companion to [the guide and video](https://blog.slogd.net/posts/how-to-shepherd-the-herd/). Rehearse one failure, one fix, and one explicit approval with two disposable local Git repositories.

**This checks a synthetic manifest.** It does not read or create a Windows image, verify bootability, start a VM, launch agents, or contact a network. The full guide shows how the same handoffs fit into Herdr and Codex. No model credentials are needed here.

- [Full technical setup guide](docs/setup.md)
- [Standalone workflow diagram](docs/workflow.svg)

## Run the rehearsal

Requires Git 2.28+ and Python 3. Run these commands from this checkout:

```sh
ROOT=$(python3 rehearsal.py init)
R1=$(git -C "$ROOT/image" rev-parse HEAD)
printf 'Rehearsal workspace: %s\n' "$ROOT"

# Reviewer: this is expected to print FAIL and exit 1.
python3 rehearsal.py review "$ROOT" "$R1"
# Lead: persist the attributed verdict separately.
python3 rehearsal.py record "$ROOT" "$R1"
```

If the result is not the expected missing offline guest driver, stop. Then:

```sh
# Worker: change the one permitted field and record an exact candidate.
R2=$(python3 rehearsal.py fix "$ROOT")
# Reviewer: rerun the same read-only check on this commit.
python3 rehearsal.py review "$ROOT" "$R2"
# Lead: persist the passing verdict; this is still not approval.
python3 rehearsal.py record "$ROOT" "$R2"
```

The **operator** makes the next decision. After inspecting the passing result, independently paste the full SHA you intend to approve; don't derive it from the worker branch or assign it automatically from the review result. Run the merge only if you approve that exact commit for **this disposable local main**:

```sh
printf 'Approved full commit ID: '
IFS= read -r APPROVED
python3 rehearsal.py integrate "$ROOT" "$R2" --approve "$APPROVED"
git -C "$ROOT/agent-exchange" log --oneline
```

The guard checks the committed verdict, recomputes the fixture check, requires the exact approved commit, and refuses a dirty or moved main. It never merges the worker branch name. **This is an educational control, not proof of reviewer identity or a production release system.** The exchange folder is writable locally; a human owns the approval step. The command above only writes under the disposable directory printed at the start.

## Try the handoffs with separate roles

| Role | Handoff |
|---|---|
| Lead | Opens the brief, names the commit and the allowed change, persists review and closeout records. |
| Capture worker | Writes only the fixture manifest in its worktree. |
| Independent reviewer | Inspects the pinned Git object, not a worktree or moving branch. |
| Operator | Approves the exact reviewed commit for the named destination. |

For a manual run with Herdr panes, use the [handoff templates](templates/). A terminal ping can point to an exchange record; it does not replace that record. See the full guide for the layout and the distinction between fixture evidence and a real VM boot.

Run `python3 -m unittest -v` to check the expected failure, fix, and approval guard.
