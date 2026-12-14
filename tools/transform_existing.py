#!/usr/bin/env python3
"""Transform existing Gashin KBs + explanations into public form for gashin-kb.

Input (VM canonical):
  ~/workspace/gashin/explanations-production/medical/knowledge/*.json (863)
  ~/workspace/gashin/explanations/medical/*/*.json (2,859)
  ~/workspace/gashin/corpus/parsed/** (question anchors)

Output (public form, in a gashin-kb working copy):
  kb/<conceptId>.json
  explanations-public/<questionId>.json

Public-form rules (Quest 007 seq 7 / seq 14 / seq 19):
- KB: keep conceptId, nameJa, nameEn, questionIds, sections (statements keep
  text + riskLevel), contrastNotes, eraConsiderations, sources (remapped to
  public IDs SRC<n> with url), researchedBy/At, verificationState.
  DROP optionCoverage (per-option mapping is problem-linked, stays private).
  Internal source IDs S<n> are remapped to SRC<n> in id fields AND in
  citation-pattern prose, e.g. "(根拠: S1、S2)" -> "(根拠: SRC1、SRC2)".
- Explanations: build questionRef (exam/session/block/number, site URL,
  source PDF anchor). Keep summary, keyPoints, aiAdvice, yomimono, tables,
  eraNote. optionExplanations -> optionReasons (label + verdict + reason +
  remapped sourceIds). DROP officialAnswerLabels, knowledgeGaps, provenance,
  review, postReviewFix, clearance, publishable, examId/curriculum/fieldId.
- EXCLUDE (do not upload, list in IMPORT_REPORT.json for dot review) any
  file whose transformed prose still contains a bare S<n> token or the
  process term "知識ファイル". A bare S<n> left after remapping is either a
  legitimate teaching symbol (e.g. S1 heart sound, dot seq 6) or a leak the
  remapper could not classify; both need human review, not silent deletion.

Usage: python3 transform_existing.py <gashin-kb-workdir>
"""
import json
import pathlib
import re
import sys

VM = pathlib.Path.home() / "workspace" / "gashin"
LEAK_ID = re.compile(r"\bS\d+\b")
LEAK_TERMS = ["知識ファイル", "執筆", "査読者", "調査役", "監査役"]
# 査読 as an adjective (査読研究/査読文献/未査読/査読原著...) is legitimate
# peer-review language. Only our-pipeline usage is a leak:
# 査読者, 査読で指摘, 査読の結果, 査読を経て, etc.
PROCESS_REVIEW = re.compile(r"査読(者|で指摘|の指摘|の結果|を経て|を実施|によって)")
# "査読" alone is legitimate in 査読研究 / 査読論文 / 査読付き (peer-reviewed).
ALLOWED_REVIEW = re.compile(r"査読(研究|論文|付き|誌)")
EXAM_JA = {
    "medical": "医師国家試験", "dentist": "歯科医師国家試験",
    "pharmacist": "薬剤師国家試験", "nurse": "看護師国家試験",
    "phn": "保健師国家試験", "midwife": "助産師国家試験",
    "radiographer": "診療放射線技師国家試験",
    "lab-technologist": "臨床検査技師国家試験",
    "physical-therapist": "理学療法士国家試験",
    "occupational-therapist": "作業療法士国家試験",
    "dietitian": "管理栄養士国家試験",
}

SEP = r"[\s、,・]*"
CITE_LIST = re.compile(r"(根拠|出典)\s*[:：]?" + SEP + r"(S\d+)(" + SEP + r"S\d+)*")
CITE_BARE = re.compile(r"(S\d+)(" + SEP + r"S\d+)*")


def remap_citations(text, mapping):
    """Remap S<n> -> SRC<n> inside citation-pattern parentheses only."""
    if not isinstance(text, str):
        return text

    def repl(m):
        inner = m.group(2)
        if CITE_LIST.fullmatch(inner) or CITE_BARE.fullmatch(inner):
            return m.group(1) + LEAK_ID.sub(lambda x: mapping.get(x.group(), x.group()), inner) + m.group(3)
        return m.group(0)

    return re.sub(r"([\(\（])([^()（）]*)([\)\）])", repl, text)


def remap_source_refs(obj, mapping):
    """Blanket-remap bare S<n> -> SRC<n> in metadata text (points, etc.),
    where S<n> unambiguously means a source id."""
    if isinstance(obj, str):
        return LEAK_ID.sub(lambda x: mapping.get(x.group(), x.group()), obj)
    if isinstance(obj, list):
        return [remap_source_refs(x, mapping) for x in obj]
    return obj


def remap_deep(obj, mapping):
    if isinstance(obj, str):
        return remap_citations(obj, mapping)
    if isinstance(obj, list):
        return [remap_deep(x, mapping) for x in obj]
    if isinstance(obj, dict):
        return {k: remap_deep(v, mapping) for k, v in obj.items()}
    return obj


def prose_has_leak(text):
    return bool(LEAK_ID.search(text) or PROCESS_REVIEW.search(text)
                or any(t in text for t in LEAK_TERMS))


def build_anchors():
    anchors = {}
    for p in (VM / "corpus" / "parsed").rglob("*.json"):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        qs = d.get("questions") if isinstance(d, dict) and isinstance(d.get("questions"), list) else None
        if not qs:
            continue
        for q in qs:
            qid = q.get("id")
            if qid and q.get("anchor"):
                anchors.setdefault(qid, q["anchor"])
    return anchors


def transform_kb(src):
    d = json.loads(src.read_text())
    mapping = {}
    sources = []
    for i, s in enumerate(d.get("sources", []), 1):
        pub = f"SRC{i}"
        mapping[s["id"]] = pub
        sources.append({
            "id": pub,
            "title": s.get("title", ""),
            "url": s.get("url", ""),
            **({"publisher": s["publisher"]} if s.get("publisher") else {}),
            **({"kind": s.get("kind")} if s.get("kind") else {}),
            **({"points": remap_source_refs(s.get("points", ""), mapping)} if s.get("points") else {}),
        })

    def remap_notes(notes):
        out_notes = []
        for n in notes or []:
            if isinstance(n, dict):
                n = dict(n)
                if "sourceIds" in n:
                    n["sourceIds"] = [mapping.get(x, x) for x in n["sourceIds"]]
                if "topic" in n and isinstance(n["topic"], str):
                    n["topic"] = LEAK_ID.sub(lambda x: mapping.get(x.group(), x.group()), n["topic"])
                if "points" in n:
                    n["points"] = remap_source_refs(n["points"], mapping)
                out_notes.append(remap_deep(n, mapping))
            else:
                out_notes.append(remap_citations(n, mapping))
        return out_notes

    sections = []
    n = 0
    for sec in d.get("sections", []):
        stmts = []
        for st in sec.get("statements", []):
            n += 1
            stmts.append({
                "id": f"C{n}",
                "text": remap_citations(st.get("text", ""), mapping),
                "riskLevel": st.get("riskLevel", "low"),
                "sourceIds": [mapping.get(s, s) for s in st.get("sourceIds", [])],
            })
        sections.append({"type": sec.get("type", ""), "title": sec.get("title", ""), "statements": stmts})
    out = {
        "conceptId": d["conceptId"],
        "nameJa": d.get("nameJa", ""),
        "nameEn": d.get("nameEn", ""),
        "questionIds": d.get("questionIds", []),
        "sections": sections,
        "contrastNotes": remap_notes(d.get("contrastNotes")),
        "eraConsiderations": remap_notes(d.get("eraConsiderations")),
        "sources": sources,
        "researchedBy": d.get("researchedBy", ""),
        "researchedAt": d.get("researchedAt", ""),
    }
    if d.get("verificationState"):
        out["verificationState"] = LEAK_ID.sub(
            lambda x: mapping.get(x.group(), x.group()), d["verificationState"])
    return out, mapping


def parse_qid(qid):
    parts = qid.split("-")
    return parts[0], int(parts[1]), parts[2], int(parts[3])


def transform_expl(src, anchors, kb_sources):
    d = json.loads(src.read_text())
    qid = d["questionId"]
    qual, session, block, num = parse_qid(qid)
    anchor = anchors.get(qid, {})
    concept = d.get("conceptId", "")
    mapping = kb_sources.get(concept, {})
    reasons = []
    for o in d.get("optionExplanations", []):
        reasons.append({
            "label": o.get("label", ""),
            "verdict": o.get("verdict", ""),
            "reason": remap_citations(o.get("explanation", ""), mapping),
            "sourceIds": [mapping.get(s.split(":")[-1], s) for s in o.get("sourceIds", [])],
        })
    return {
        "questionRef": {
            "exam": EXAM_JA.get(qual, qual),
            "session": session,
            "block": block,
            "number": num,
            "siteUrl": f"https://gashin.slophilia.com/{qual}/q/{session}-{block}-{num:03d}",
            "sourcePdf": anchor.get("sourcePdfName", ""),
            "sourcePdfSha256": anchor.get("sourcePdfSha256", ""),
            "sourcePdfPages": [anchor.get("startPage"), anchor.get("endPage")] if anchor.get("startPage") else [],
        },
        "kbConceptId": concept,
        "kbSha": "pending-merge",
        "summary": remap_citations(d.get("summary") or "", mapping),
        "keyPoints": [remap_citations(x or "", mapping) for x in d.get("keyPoints", [])],
        "optionReasons": reasons,
        "aiAdvice": remap_citations(d.get("aiAdvice") or "", mapping),
        "yomimono": remap_citations(d.get("yomimono") or "", mapping),
        "tables": remap_deep(d.get("tables", []), mapping),
        "eraNote": remap_citations(d.get("eraNote") or "", mapping),
        "correctionHistory": [],
    }


def kb_prose(out):
    parts = [st["text"] for sec in out["sections"] for st in sec["statements"]]
    parts += [sec.get("title", "") for sec in out["sections"]]
    for src in out["sources"]:
        pts = src.get("points", "")
        parts.append(pts if isinstance(pts, str) else json.dumps(pts, ensure_ascii=False))
    for n in out["contrastNotes"] + out["eraConsiderations"]:
        if isinstance(n, dict):
            parts.append(str(n.get("text", "")))
            pts = n.get("points", "")
            parts.append(pts if isinstance(pts, str) else json.dumps(pts, ensure_ascii=False))
        else:
            parts.append(str(n))
    return " ".join(parts)


def expl_prose(out):
    parts = [out.get("summary") or "", out.get("aiAdvice") or "", out.get("yomimono") or "", out.get("eraNote") or ""]
    parts += [x or "" for x in out.get("keyPoints", [])]
    parts += [(r["reason"] or "") for r in out.get("optionReasons", [])]
    parts.append(json.dumps(out.get("tables", []), ensure_ascii=False))
    return " ".join(parts)


def main():
    out_root = pathlib.Path(sys.argv[1])
    (out_root / "kb").mkdir(parents=True, exist_ok=True)
    (out_root / "explanations-public").mkdir(parents=True, exist_ok=True)
    anchors = build_anchors()
    print(f"anchors built: {len(anchors)} questions")

    kb_sources = {}
    kb_ok, kb_flag = 0, []
    for src in sorted((VM / "explanations-production" / "medical" / "knowledge").glob("*.json")):
        out, mapping = transform_kb(src)
        kb_sources[out["conceptId"]] = mapping
        if prose_has_leak(kb_prose(out)):
            kb_flag.append(src.name)
            continue
        (out_root / "kb" / src.name).write_text(json.dumps(out, ensure_ascii=False, indent=2))
        kb_ok += 1

    uploaded_kb = {p.stem for p in (out_root / "kb").glob("*.json")}
    expl_ok, expl_flag, expl_held = 0, [], []
    for src in sorted((VM / "explanations").rglob("*.json")):
        d = json.loads(src.read_text())
        out = transform_expl(src, anchors, kb_sources)
        if prose_has_leak(expl_prose(out)):
            expl_flag.append(src.name)
            continue
        if out["kbConceptId"] not in uploaded_kb:
            # KB still under dot review: hold the explanation so no SRC<n>
            # reference dangles. Follows in the second batch with its KB.
            expl_held.append(src.name)
            continue
        (out_root / "explanations-public" / f"{d['questionId']}.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2))
        expl_ok += 1

    report = {
        "kbUploaded": kb_ok, "kbFlagged": kb_flag,
        "explanationsUploaded": expl_ok, "explanationsFlagged": expl_flag,
        "explanationsHeldForKb": expl_held,
        "anchors": len(anchors),
    }
    (out_root / "IMPORT_REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
