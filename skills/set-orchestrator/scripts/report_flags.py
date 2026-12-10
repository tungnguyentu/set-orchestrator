#!/usr/bin/env python3
"""Phrases in a worker's report that say a part of the work was left out.

A worker that writes "the second tab is not done" only in its summary used to pass the gate: the
--not-done list was empty, so nothing stopped settle.sh. This module holds the phrase list, in
English and in Vietnamese, in one place so it can grow, and the scan that settle.sh runs over the
report's summary and over each step's notes.

  report_flags.py REPORT.json      print one JSON object {"flags": [{where, phrase, sentence}]}

A hit is a warning with the sentence that matched, and settle.sh fails the Task until the
coordinator judges it (--accept-partial or --follow-up), the same as a --not-done item.

What the heuristic does NOT catch, by design (it would cost false positives):
  - a negation that does not sit in front of the phrase: "the export was not skipped" hits.
  - a phrase in a language other than English or Vietnamese.
  - work left out that is described without any of these words.
A false hit costs one line of judgement; a missed gap reaches the user as a broken feature, so the
list errs towards hitting.
"""
import json
import re
import sys
import unicodedata

# Each entry is a regular expression matched case-insensitively, except TODO, which is matched as an
# upper-case word so that "todo list" in prose does not hit. Add new phrases here and nowhere else.
PHRASES = (
    r"not\s+done",
    r"not\s+implemented",
    r"did\s+not",
    r"didn'?t",
    r"skipped",
    r"skipping",
    r"left\s+out",
    r"could\s+not",
    r"couldn'?t",
    r"unable\s+to",
    r"chưa\s+làm",
    r"chưa\s+xong",
    r"chưa\s+xử\s+lý",
    r"bỏ\s+qua",
    r"không\s+làm\s+được",
    r"chưa\s+hỗ\s+trợ",
)
CASE_SENSITIVE = (r"\bTODO\b",)

# Text right in front of a phrase that turns it into "nothing is missing". A comma ends the reach of
# every one of them, because "No time left, export skipped" is a gap and not a denial.
#   "nothing"/"none": up to four words in front ("none of the steps were skipped")
#   "no": up to two words ("no TODO left"), so "I had no access so I could not run it" still hits
#   "không": directly in front only ("không bỏ qua"), so "Không, phần export chưa làm" still hits
NEG_MANY = re.compile(r"\b(?:nothing|none)\b(?:\s+[^\s,]+){0,4}\s*$", re.I | re.U)
NEG_NO = re.compile(r"\bno\b(?:\s+[^\s,]+){0,2}\s*$", re.I | re.U)
NEG_KHONG = re.compile(r"\bkhông\s*$", re.I | re.U)
# "không làm được" starts with the negation word itself, so it must survive the negation check
SELF_NEGATED = ("không",)

# "41 passed, 2 skipped", "skipped: 0": a test count, not work that was left out. Only skipped and
# skipping are ever counted this way; every other phrase keeps its meaning next to a number.
COUNTED = re.compile(r"^skipp", re.I)
# a number right after one of these names an item of the work, so "Step 3 skipped" is a gap
LABEL_BEFORE = re.compile(r"\b(?:step|tab|item|part|phase|phần|bước|mục)\s+$", re.I | re.U)
COUNT_BEFORE = re.compile(r"\d+\s*$|\d+\s+tests?\s*$", re.I)
COUNT_AFTER = re.compile(r"^\s*[:=]\s*\d")
# How much text in front of and behind a phrase decides it, and how long a sentence may be. Both
# bound the work per phrase, so an 85 KB one-line summary is scanned in well under a second.
LOOK_BEHIND = 200
LOOK_AHEAD = 40
PIECE = 2000


def sentences(text):
    """The text as sentences, newlines and bullet markers counted as breaks.

    A sentence longer than PIECE is cut into pieces of that length, so one enormous line costs
    linear time instead of quadratic. A gap late in such a line still lands in a piece of its own."""
    t = unicodedata.normalize("NFC", str(text or ""))
    out = []
    for part in re.split(r"(?<=[.!?;])\s+|\n+", t):
        s = " ".join(part.split())
        while len(s) > PIECE:
            out.append(s[:PIECE])
            s = s[PIECE:]
        if s:
            out.append(s)
    return out


def negated(before):
    """True when the text in front of the phrase denies it."""
    return bool(NEG_MANY.search(before) or NEG_NO.search(before) or NEG_KHONG.search(before))


def is_count(before, after):
    """True when the number next to a skipped/skipping is a test count and not an item of the work."""
    m = COUNT_BEFORE.search(before)
    if m and not LABEL_BEFORE.search(before[:m.start()]):
        return True
    return bool(COUNT_AFTER.match(after))


def hits(text):
    """[(phrase, sentence)] for every sentence of the text that says work was left out."""
    out = []
    for s in sentences(text):
        for pat, flags in [(p, re.I | re.U) for p in PHRASES] + [(p, re.U) for p in CASE_SENSITIVE]:
            for m in re.finditer(pat, s, flags):
                before = s[max(0, m.start() - LOOK_BEHIND):m.start()]
                after = s[m.end():m.end() + LOOK_AHEAD]
                word = m.group(0).split()[0].lower() if m.group(0).split() else ""
                if word not in SELF_NEGATED and negated(before):
                    continue
                if COUNTED.match(m.group(0)) and is_count(before, after):
                    continue
                out.append((m.group(0), s))
                break
            else:
                continue
            break
    return out


def step_notes(report):
    """[(where, notes)] of a report's steps, whether steps is a list or an object keyed by step id."""
    steps = report.get("steps")
    if isinstance(steps, list):
        return [(f"step {s.get('id')} notes", s.get("notes")) for s in steps if isinstance(s, dict)]
    if isinstance(steps, dict):
        out = []
        for key, s in steps.items():
            notes = s.get("notes") if isinstance(s, dict) else s
            ident = (s.get("id") if isinstance(s, dict) else None) or key
            out.append((f"step {ident} notes", notes))
        return out
    return []


def scan_report(report):
    """[{where, phrase, sentence}] over a report's summary, its doneSummary and every step's notes.

    doneSummary is the worker's last statement, written by orca-done.sh --summary. summary is what
    write-report.py wrote, and it stays until the worker rewrites it."""
    flags = []
    if not isinstance(report, dict):
        return flags
    fields = [("summary", report.get("summary")), ("done summary", report.get("doneSummary"))]
    for where, text in fields + step_notes(report):
        for phrase, sentence in hits(text):
            flags.append({"where": where, "phrase": phrase, "sentence": sentence[:300]})
    return flags


def scan_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            return scan_report(json.load(f))
    except Exception:
        return []


if __name__ == "__main__":
    print(json.dumps({"flags": scan_file(sys.argv[1] if len(sys.argv) > 1 else "")}, ensure_ascii=False))
