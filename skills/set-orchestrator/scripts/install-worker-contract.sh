#!/usr/bin/env bash
# Install the shared worker contract into a pane: <pane>/.orca/worker-contract.md
# Workers read it once; per-dispatch briefs stay short and point to it.
#
# Usage:
#   install-worker-contract.sh --pane <pane path> --skill <abs skill dir> \
#     --family ak|ce|superpowers|pstack|none [--orca <exe>] [--force]
#
# Method/Context lines come from the "Method and Context lines per skill family" table in
# references/skill-families.md (single source of truth, data this script parses).
# Idempotent: when the file exists, only the marked skill/Method/Context blocks are rewritten
# (the rest stays byte-stable) and nothing is written if they are unchanged. --force rewrites
# the whole file from references/worker-contract.md.
# Version: the template's `<!-- worker-contract:vN -->` marker. An installed file with another
# version is rewritten whole, so a rule that changed outside the marked blocks reaches the pane.
# Bump N in the template whenever its text outside the marked blocks changes.
# A file without the version marker or without the three marked blocks (not written by this script) is
# refused (exit 1), whatever its version: rerun with --force to replace it.
# Orca executable: --orca, else orch_state.py orca-exe (the lookup every script shares).
# Also adds `.orca/` to the repo's .git/info/exclude (local only).
# Exit: 0 installed/updated/unchanged; 1 a file without markers; 2 bad arguments or unparseable files.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PANE=""; SKILL=""; FAMILY=""; FORCE=0; ORCA_EXE=""
die() { echo "install-worker-contract.sh: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --pane) PANE="${2:-}"; shift 2 ;;
    --skill) SKILL="${2:-}"; shift 2 ;;
    --family) FAMILY="${2:-}"; shift 2 ;;
    --orca) ORCA_EXE="${2:-}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) die "unknown argument $1" ;;
  esac
done
[ -n "$ORCA_EXE" ] || ORCA_EXE="$(python3 "$HERE/orch_state.py" orca-exe)"
[ -n "$PANE" ] || die "--pane is required"
[ -d "$PANE" ] || die "pane not found: $PANE"
[ -n "$SKILL" ] || SKILL="$(cd "$HERE/.." && pwd)"
case "$SKILL" in /*) ;; *) die "--skill must be an absolute path" ;; esac
[ -f "$SKILL/scripts/orca-done.sh" ] || die "not a set-orchestrator skill dir (no scripts/orca-done.sh): $SKILL"
case "$FAMILY" in ak|ce|superpowers|pstack|none) ;; *) die "--family must be ak|ce|superpowers|pstack|none" ;; esac

TEMPLATE="$SKILL/references/worker-contract.md"
TABLE="$SKILL/references/skill-families.md"
[ -f "$TEMPLATE" ] || die "template not found: $TEMPLATE"
[ -f "$TABLE" ] || die "table not found: $TABLE"
DEST_DIR="$PANE/.orca"
DEST="$DEST_DIR/worker-contract.md"
mkdir -p "$DEST_DIR"

python3 - "$TEMPLATE" "$TABLE" "$DEST" "$SKILL" "$FAMILY" "$ORCA_EXE" "$FORCE" <<'PY'
import os, re, sys
template, table, dest, skill, family, orca, force = sys.argv[1:8]
force = force == "1"
TAIL = ("In a Pi terminal a skill is called as `/skill:<name>` without any plugin prefix, for example "
        "`/skill:ak-cook` or `/skill:poteto-mode`. "
        "In a Codex terminal a skill is called with `$`, for example `$pstack:poteto-mode`. "
        "In an OpenCode terminal a skill has no slash command and no plugin prefix: load it by its name with "
        "the skill tool, for example the skill `poteto-mode` or `ak-cook`. "
        "If a named skill is not installed in this terminal, say so in your worker_done summary and work without it.")

rows = {}
in_sec = False
for line in open(table, encoding="utf-8"):
    if line.startswith("## "):
        in_sec = line.strip().lower().startswith("## method and context lines per skill family")
        continue
    if not in_sec or not line.startswith("| `"):
        continue
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) < 3:
        continue
    m = re.match(r"`([a-z]+)`", cells[0])
    if m:
        rows[m.group(1)] = (cells[1], cells[2])
if family not in rows:
    sys.exit(f"install-worker-contract.sh: family {family!r} not found in table of {table}")
method, context = rows[family]
ref = re.fullmatch(r"Same as `([a-z]+)`\.?", context)
if ref and ref.group(1) in rows:
    context = rows[ref.group(1)][1]
method_block = f"Skill family: `{family}`. {method} {TAIL}"
context_block = context
# Decisions the user already made live in Claude Code's project memory. Claude workers have it in
# context; Codex, Grok, Antigravity and Pi workers do not, so the contract points at the file.
import subprocess
pane = os.path.dirname(os.path.dirname(dest))
try:
    common = subprocess.run(["git", "-C", pane, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True, timeout=10).stdout.strip()
except Exception:
    common = ""
# worktrees share the memory of the main repository
root = os.path.dirname(common) if os.path.basename(common) == ".git" else pane
memory = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects",
                      re.sub(r"[^A-Za-z0-9]", "-", root), "memory", "MEMORY.md")
if os.path.isfile(memory):
    context_block += (f" Decisions the user already made for this project are listed in `{memory}`; when you are not "
                      "a Claude Code session, read it once before you change a screen, a column, a text or a data rule.")
# A project-local verification skill (made by pstack's create-verification-skill, or by hand) lets the
# worker drive the real application itself, so the user is not the one who tests and pastes errors back.
import glob
verify = [d for r in dict.fromkeys((pane, root))  # the pane's own checkout first, then the main repository
                for base in (".claude", ".cursor", ".agents", ".codex")
                for d in glob.glob(os.path.join(r, base, "skills", "verify-*"))
                if os.path.isfile(os.path.join(d, "SKILL.md"))]
if verify:
    context_block += (f" This project has a verification skill in `{verify[0]}`: read its SKILL.md and its feature map "
                      "(`features/`). For a change a user can see or trigger, drive the real application with it before "
                      "worker_done, the way a user would, and put the proof (what you did, what you saw, the path of the "
                      "screenshot or output) in your report. Do not ask the user to test for you. When you had to find "
                      "a feature that the map does not describe, add it to the map in the same commit.")
    context_block += (" After your own feature works, also use the features in the map that share a screen, a table or "
                      "a module with your change, and report each one as unchanged or different.")
# every family: a new feature must not break an old one
context_block += (" When you change code that other callers use (a shared function, component, table or endpoint), find "
                  "those callers, run their tests or use their features before worker_done, and name each caller with "
                  "its result in your report. Never weaken or skip an existing test to make your change pass.")
skill_block = None  # taken from rendered template

tpl = open(template, encoding="utf-8").read()
rendered = (tpl.replace("{{SKILL_DIR}}", skill).replace("{{ORCA}}", orca)
               .replace("{{METHOD}}", method_block).replace("{{CONTEXT}}", context_block))

def block(text, name):
    m = re.search(rf"(<!-- worker-contract:{name}:start -->\n)(.*?)(\n?<!-- worker-contract:{name}:end -->)", text, re.S)
    return m

names = ("skill", "method", "context")
VERSION = re.compile(r"<!-- worker-contract:v(\d+) -->")
want_version = VERSION.search(rendered)
if not want_version:
    sys.exit(f"install-worker-contract.sh: {template} has no <!-- worker-contract:vN --> version marker")
if force or not os.path.exists(dest):
    new, status = rendered, ("rewritten (--force)" if os.path.exists(dest) else "installed")
else:
    cur = open(dest, encoding="utf-8").read()
    have_version = VERSION.search(cur)
    # a file this script did not write (no version marker, or not the three marked blocks) is never replaced
    if not have_version or not all(block(cur, n) for n in names):
        sys.exit(f"install-worker-contract.sh: {dest} exists without contract markers; rerun with --force")
    if have_version.group(1) != want_version.group(1):
        # the rules outside the marked blocks changed: the whole file is the template's again
        new, status = rendered, f"rewritten (contract v{have_version.group(1)} -> v{want_version.group(1)})"
    else:
        new = cur
        for n in names:
            want = block(rendered, n).group(2)
            m = block(new, n)
            new = new[:m.start(2)] + want + new[m.end(2):]
        status = "unchanged" if new == cur else "updated (skill/Method/Context blocks)"
if status != "unchanged":
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, dest)
import json
print(json.dumps({"ok": True, "path": dest, "status": status, "family": family, "skill": skill}))
PY

# Keep .orca/ out of commits (local exclude only).
if EXC="$(git -C "$PANE" rev-parse --git-path info/exclude 2>/dev/null)"; then
  case "$EXC" in /*) ;; *) EXC="$PANE/$EXC" ;; esac
  mkdir -p "$(dirname "$EXC")"
  grep -qxF '.orca/' "$EXC" 2>/dev/null || echo '.orca/' >> "$EXC"
fi
