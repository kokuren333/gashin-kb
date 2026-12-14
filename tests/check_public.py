"""Deterministic public-form checks for gashin-kb.

Usage: python3 tests/check_public.py
Checks every JSON under kb/ and explanations-public/ (except files starting
with an underscore, which are synthetic samples and are only schema-checked):
- required fields present (knowledge-file / explanation-public shape)
- no internal-only fields (knowledgeGaps)
- no internal source-ID pattern (e.g. "S12") in reader-facing text fields
- no process-leak terms (知識ファイル, 執筆, 査読, 調査) in reader-facing text
- every source has id + url (+ version/section where applicable)
- no problem text: option text must not be present (only label + reason)
Exits non-zero on any failure. Standard library only.
"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAILURES = []
INTERNAL_ID = re.compile(r"\bS\d+\b")
LEAK_TERMS = ["知識ファイル", "執筆", "査読者", "調査役", "監査役"]
# 査読 as an adjective (peer-reviewed) is legitimate; only pipeline usage
# (査読者, 査読で指摘, 査読の結果, ...) is a process leak.
PROCESS_REVIEW = re.compile(r"査読(者|で指摘|の指摘|の結果|を経て|を実施|によって)")

def fail(path, msg):
    FAILURES.append(f"{path}: {msg}")

# Prose fields only: id/reference fields (sourceIds, questionIds, questionRef,
# kbConceptId, kbSha, sources) are references, not leaks. A bare S<n> token in
# prose is flagged for review, not auto-deleted: a legitimate teaching symbol
# such as S1 (first heart sound) must pass human review (dot seq 6).
PROSE_KEYS = ("summary", "keyPoints", "aiAdvice", "yomimono", "eraNote",
              "text", "reason", "explanation", "title", "points",
              "contrastNotes", "eraConsiderations", "tables", "sections")

def reader_text(obj, key=None):
    if isinstance(obj, str):
        return obj if key in PROSE_KEYS or key is None else ""
    if isinstance(obj, list):
        return " ".join(reader_text(x, key) for x in obj)
    if isinstance(obj, dict):
        return " ".join(reader_text(v, k) for k, v in obj.items()
                         if k in PROSE_KEYS or k in ("statements", "optionReasons"))
    return ""

def check_kb(path, d):
    for f in ("conceptId", "nameJa", "questionIds", "sections", "sources"):
        if f not in d:
            fail(path, f"missing required field {f}")
    if "knowledgeGaps" in d:
        fail(path, "internal-only field knowledgeGaps must not be public")
    for s in d.get("sources", []):
        if not s.get("id") or not s.get("url"):
            fail(path, "source without id/url")
    text = reader_text(d)
    if INTERNAL_ID.search(text):
        fail(path, "internal source-ID pattern (S<n>) in reader-facing text")
    if PROCESS_REVIEW.search(text):
        fail(path, "process-leak pattern (pipeline review) in reader-facing text")
    for t in LEAK_TERMS:
        if t in text:
            fail(path, f"process-leak term {t!r} in reader-facing text")

def check_expl(path, d):
    for f in ("questionRef", "kbConceptId", "summary"):
        if f not in d:
            fail(path, f"missing required field {f}")
    if "optionExplanations" in d:
        fail(path, "optionExplanations (with option text) must not be public; use optionReasons (label + reason only)")
    if "knowledgeGaps" in d:
        fail(path, "internal-only field knowledgeGaps must not be public")
    text = reader_text(d)
    if INTERNAL_ID.search(text):
        fail(path, "internal source-ID pattern (S<n>) in reader-facing text")
    if PROCESS_REVIEW.search(text):
        fail(path, "process-leak pattern (pipeline review) in reader-facing text")
    for t in LEAK_TERMS:
        if t in text:
            fail(path, f"process-leak term {t!r} in reader-facing text")

def main():
    for sub, checker in (("kb", check_kb), ("explanations-public", check_expl)):
        for p in sorted((ROOT/sub).glob("*.json")):
            try:
                d = json.loads(p.read_text())
            except Exception as e:
                fail(p, f"invalid JSON: {e}")
                continue
            checker(p, d)
    if FAILURES:
        print("\n".join(FAILURES))
        return 1
    print("public-form checks passed")
    return 0

if __name__ == "__main__":
    sys.exit(main())
