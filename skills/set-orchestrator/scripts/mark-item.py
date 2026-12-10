#!/usr/bin/env python3
"""Mark one checklist item as passed (or not) with evidence. Any agent can call it.

Usage:
  mark-item.py --checklist PATH --id N --evidence "<cmd -> exit 0 | commit <sha> | path/file.ext:LINE>" [--fail]
  mark-item.py --checklist PATH --id N --run "<command>" [--evidence "<extra note>"] [--expect-fail]

--run executes the command with sh -c in the cwd and records "<command> -> exit N" as evidence
(plus the --evidence note). The item passes only when the command exits 0 (with --expect-fail:
only when it exits non-zero, for a "write a failing test first" step). --fail always keeps it open.
The script exits with 0 when the item ends up passing, 1 when it does not, 2 on bad input.

Only `passes` and `evidence` of that item change; step text, ids and specHash are untouched.
verify-checklist.py checks evidence: "commit <sha>" must exist, file:line must exist and be in
range, "-> exit N" with N != 0 fails unless it ends with "(expected fail)"; a typed
"<cmd> -> exit 0" that is not an acceptance command, and plain text, are flagged "unverified".

Progress: in an Orca terminal (ORCA_TERMINAL_HANDLE set) that is the checklist's worker, of a checklist
that names its Task, a mark also posts the step as a passive note on the active Dispatch:
`<orca> orchestration task-update --note "step k/N: <step, short>" --from <handle>` (orca from
orch_state.py orca-exe). Best effort: it waits at most NOTE_TIMEOUT seconds, prints nothing, and never
changes the exit code or the one JSON line on stdout.
"""
import argparse, json, os, signal, subprocess, sys

NOTE_TIMEOUT = 5  # seconds a progress note may take before it is dropped
NOTE_STEP_CHARS = 120


def post_progress(data, item_id, passes):
    """Send "step k/N: <step>" as a task-update note; any failure or a slow Orca is ignored."""
    handle = os.environ.get("ORCA_TERMINAL_HANDLE", "")
    items = data.get("items") or []
    if not handle or not data.get("taskId") or not items or data.get("worker") not in (None, "", handle):
        return
    try:
        k = next(n for n, it in enumerate(items, 1) if str(it.get("id")) == str(item_id))
        step = " ".join(str(items[k - 1].get("step") or "").split())
        if len(step) > NOTE_STEP_CHARS:
            step = step[:NOTE_STEP_CHARS - 3].rstrip() + "..."
        note = f"step {k}/{len(items)}: {step}" + ("" if passes else " (not passed)")
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import orch_state
        p = subprocess.Popen([orch_state.orca_exe(), "orchestration", "task-update", "--note", note[:500],
                              "--from", handle], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            p.wait(timeout=NOTE_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checklist", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--evidence", default="")
    ap.add_argument("--run", help="command to execute; its exit code becomes the evidence")
    ap.add_argument("--expect-fail", action="store_true", help="with --run: pass when the command exits non-zero")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--fail", action="store_true", help="record evidence but keep passes=false")
    a = ap.parse_args()

    passes = not a.fail
    evidence = a.evidence.strip()
    if a.run:
        try:
            r = subprocess.run(a.run, shell=True, capture_output=True, text=True, timeout=a.timeout)
            rc = r.returncode
            sys.stderr.write((r.stdout + r.stderr)[-2000:])
        except subprocess.TimeoutExpired:
            rc = 124
        ok = (rc != 0) if a.expect_fail else (rc == 0)
        passes = passes and ok
        evidence = (f"{a.run.strip()} -> exit {rc}" + (" (expected fail)" if a.expect_fail and rc != 0 else "")
                    + (f" ({evidence})" if evidence else ""))
    if not evidence:
        print("mark-item: --evidence (or --run) must not be empty", file=sys.stderr)
        return 2

    with open(a.checklist, encoding="utf-8") as f:
        data = json.load(f)
    for it in data.get("items", []):
        if str(it.get("id")) == str(a.id):
            it["passes"] = passes
            it["evidence"] = evidence
            break
    else:
        print(f"mark-item: no item with id {a.id} in {a.checklist}", file=sys.stderr)
        return 2
    tmp = a.checklist + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, a.checklist)
    done = sum(1 for i in data["items"] if i.get("passes") and str(i.get("evidence", "")).strip())
    post_progress(data, a.id, passes)
    print(json.dumps({"ok": True, "id": str(a.id), "passes": passes, "evidence": evidence,
                      "progress": f"{done}/{len(data['items'])}"}, ensure_ascii=False))
    return 0 if passes or a.fail else 1


if __name__ == "__main__":
    sys.exit(main())
