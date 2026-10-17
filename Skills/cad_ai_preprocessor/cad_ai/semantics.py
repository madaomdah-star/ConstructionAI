"""AI_INFERENCE: discipline classification, title block, revisions.

Inferences are never promoted to CAD facts.  Each carries the evidence it
was derived from and a confidence that is an explicit, reproducible ratio
(evidence weight for the category / total evidence weight), never a
free-floating number.  Missing metadata is reported as null with a reason.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

CATEGORIES = ["ARCHITECTURE", "STRUCTURE", "LANDSCAPE", "LAGOON", "CIVIL", "SURVEY", "MEP",
              "DRAINAGE", "IRRIGATION", "ELECTRICAL", "LIGHTING", "CONCRETE", "REBAR",
              "WATERPROOFING", "LINER", "GRID", "LEVEL", "ANNOTATION"]

# NCS / AIA layer discipline designators
LAYER_PREFIX = {"A": "ARCHITECTURE", "S": "STRUCTURE", "L": "LANDSCAPE", "C": "CIVIL",
                "V": "SURVEY", "M": "MEP", "P": "MEP", "F": "MEP", "E": "ELECTRICAL",
                "T": "ELECTRICAL", "G": "ANNOTATION", "D": "DRAINAGE"}

KEYWORDS: dict[str, list[str]] = {
    "ARCHITECTURE": [r"\bARCH", r"\bDOOR", r"\bWINDOW", r"\bPARTITION", r"\bFLOOR PLAN", r"معماري", r"باب", r"نافذة"],
    "STRUCTURE": [r"\bSTRUCT", r"\bBEAM", r"\bCOLUMN", r"\bSLAB", r"\bFOUNDATION", r"\bFOOTING", r"\bPILE", r"إنشائي", r"كمرة", r"عمود", r"بلاطة", r"أساسات"],
    "LANDSCAPE": [r"\bLANDSC", r"\bPLANT", r"\bTREE", r"\bSHRUB", r"\bHARDSCAPE", r"\bSOFTSCAPE", r"لاندسكيب", r"تنسيق", r"أشجار", r"زراعة"],
    "LAGOON": [r"\bLAGOON", r"\bPOOL\b", r"\bWATER FEATURE", r"\bBEACH", r"بحيرة", r"لاجون", r"مسبح"],
    "CIVIL": [r"\bCIVIL", r"\bROAD", r"\bKERB", r"\bCURB", r"\bPAVEMENT", r"\bEARTHWORK", r"\bGRADING", r"طريق", r"رصيف"],
    "SURVEY": [r"\bSURVEY", r"\bTOPO", r"\bCONTOUR", r"\bSPOT LEVEL", r"\bBENCHMARK", r"مساحة", r"كنتور"],
    "MEP": [r"\bMECH", r"\bHVAC", r"\bDUCT", r"\bPLUMB", r"\bFIRE\b", r"\bSPRINKLER", r"\bPIPE", r"تكييف", r"سباكة"],
    "DRAINAGE": [r"\bDRAIN", r"\bSTORM", r"\bSEWER", r"\bMANHOLE", r"\bGULLY", r"\bINVERT", r"صرف", r"تصريف", r"غرفة تفتيش"],
    "IRRIGATION": [r"\bIRRIG", r"\bDRIP", r"\bSPRAY", r"\bVALVE BOX", r"\bEMITTER", r"ري\b", r"الري", r"تنقيط"],
    "ELECTRICAL": [r"\bELEC", r"\bCABLE", r"\bPANEL", r"\bFEEDER", r"\bDB\b", r"\bSWITCH", r"كهرباء", r"كابل"],
    "LIGHTING": [r"\bLIGHT", r"\bLUMIN", r"\bLAMP", r"\bBOLLARD", r"إنارة", r"اضاءة", r"إضاءة"],
    "CONCRETE": [r"\bCONC", r"\bR\.?C\.?\b", r"\bC\d{2}\b", r"\bBLINDING", r"\bGRADE \d", r"خرسان"],
    "REBAR": [r"\bREBAR", r"\bREINF", r"\bT\d{1,2}@", r"\bY\d{1,2}@", r"\bBAR\b", r"\bSTIRRUP", r"تسليح", r"حديد"],
    "WATERPROOFING": [r"\bWATERPROOF", r"\bMEMBRANE", r"\bTANKING", r"\bBITUMEN", r"عزل مائي", r"عزل"],
    "LINER": [r"\bLINER", r"\bHDPE", r"\bGEOMEMBRANE", r"\bGEOTEXTILE", r"\bPVC LINER", r"بطانة"],
    "GRID": [r"\bGRID", r"محاور", r"شبكة"],
    "LEVEL": [r"\bLEVEL", r"\bFFL\b", r"\bTOC\b", r"\bTOS\b", r"\bEL\.?\s*[-+]?\d", r"\bF\.?G\.?L", r"منسوب"],
    "ANNOTATION": [r"\bANNO", r"\bTEXT", r"\bDIM", r"\bNOTE", r"\bTAG", r"ملاحظ"],
}
_KW = {c: [re.compile(p, re.I) for p in ps] for c, ps in KEYWORDS.items()}

W_TITLEBLOCK = 5.0
W_FILENAME = 2.0
W_LAYER = 1.0
W_TEXT = 0.5


def classify_layer(name: str) -> list[dict]:
    out = []
    m = re.match(r"^([A-Z])-", name.upper())
    if m and m.group(1) in LAYER_PREFIX:
        out.append({"category": LAYER_PREFIX[m.group(1)],
                    "evidence": f"layer prefix '{m.group(1)}-' (NCS/AIA discipline designator)"})
    for cat, rxs in _KW.items():
        for rx in rxs:
            if rx.search(name.replace("_", " ").replace("-", " ")) or rx.search(name):
                out.append({"category": cat, "evidence": f"layer name matches /{rx.pattern}/"})
                break
    return out


def classify_drawing(rel_path: str, layers: list[dict], layer_entity_counts: dict[str, int],
                     texts: list[dict], title_block: dict) -> dict:
    scores: dict[str, float] = defaultdict(float)
    evidence: dict[str, list[str]] = defaultdict(list)
    tb_disc = (title_block.get("fields", {}).get("discipline") or {}).get("value")
    if tb_disc:
        for cat, rxs in _KW.items():
            if any(rx.search(tb_disc) for rx in rxs) or tb_disc.upper().startswith(cat[:5]):
                scores[cat] += W_TITLEBLOCK
                evidence[cat].append(f"title block DISCIPLINE = '{tb_disc}'")
    stem = Path(rel_path).stem
    m = re.match(r"^([A-Z])[-_]?\d", stem.upper())
    if m and m.group(1) in LAYER_PREFIX:
        cat = LAYER_PREFIX[m.group(1)]
        scores[cat] += W_FILENAME
        evidence[cat].append(f"file name '{stem}' starts with discipline letter '{m.group(1)}'")
    for cat, rxs in _KW.items():
        if any(rx.search(rel_path.replace("_", " ")) for rx in rxs):
            scores[cat] += W_FILENAME
            evidence[cat].append(f"path '{rel_path}' contains a {cat.lower()} keyword")
    total_ents = sum(layer_entity_counts.values()) or 1
    layer_cls = {}
    for l in layers:
        cls = classify_layer(l["name"])
        layer_cls[l["name"]] = cls
        n = layer_entity_counts.get(l["name"], 0)
        if not n:
            continue
        for c in cls:
            w = W_LAYER * n / total_ents
            scores[c["category"]] += w
            evidence[c["category"]].append(f"layer '{l['name']}' ({n} entities): {c['evidence']}")
    hits: dict[str, int] = defaultdict(int)
    for t in texts:
        s = t.get("clean_text", "")
        for cat, rxs in _KW.items():
            if any(rx.search(s) for rx in rxs):
                hits[cat] += 1
    for cat, n in hits.items():
        scores[cat] += W_TEXT * min(n, 10) / 10
        evidence[cat].append(f"{n} annotation text(s) contain {cat.lower()} keywords")
    total = sum(scores.values())
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    return {
        "kind": "AI_INFERENCE",
        "disciplines": [{"category": c, "confidence": round(s / total, 4),
                         "evidence": evidence[c]} for c, s in ranked],
        "confidence_definition": (f"category evidence weight / total evidence weight; weights: "
                                  f"title block {W_TITLEBLOCK}, file name {W_FILENAME}, layer {W_LAYER} "
                                  f"x entity share, text {W_TEXT} x min(hits,10)/10"),
        "layer_classification": layer_cls,
        "note": "inference only - not an engineering fact",
    }


# ------------------------------------------------------------ title block

TB_FIELDS = {
    "project": [r"^PROJ", r"^PROJECT", r"^JOB"],
    "drawing_number": [r"^DWG_?NO", r"^DRG_?NO", r"^DRAWING_?NO", r"^DWGNO", r"^SHEET_?NO", r"^DOC_?NO", r"^DRAWING_?NUMBER"],
    "drawing_title": [r"^TITLE", r"^DWG_?TITLE", r"^DRAWING_?TITLE", r"^SHEET_?TITLE"],
    "revision": [r"^REV$", r"^REV_?NO", r"^REVISION", r"^REV\b"],
    "date": [r"^DATE", r"^ISSUE_?DATE"],
    "discipline": [r"^DISC", r"^DISCIPLINE"],
    "scale": [r"^SCALE"],
    "status": [r"^STATUS", r"^ISSUE_?STATUS", r"^PURPOSE"],
    "designer": [r"^DRAWN", r"^DESIGN", r"^DRN"],
    "checker": [r"^CHECK", r"^CHK"],
    "approver": [r"^APPR", r"^APPROVED"],
    "consultant": [r"^CONSULT"],
    "contractor": [r"^CONTRACT"],
    "client": [r"^CLIENT", r"^OWNER", r"^EMPLOYER"],
}
_TB = {k: [re.compile(p, re.I) for p in v] for k, v in TB_FIELDS.items()}
STATUS_FLAGS = {
    "IFC": [r"\bIFC\b", r"ISSUED FOR CONSTRUCTION", r"FOR CONSTRUCTION"],
    "SHOP_DRAWING": [r"SHOP\s*DRAWING", r"\bSD\b"],
    "AS_BUILT": [r"AS[\s-]*BUILT", r"AS[\s-]*CONSTRUCTED", r"RECORD DRAWING"],
    "FOR_APPROVAL": [r"FOR APPROVAL", r"FOR REVIEW"],
    "TENDER": [r"\bTENDER\b"],
}
LABELS = {
    "drawing_number": re.compile(r"^(DRAWING|DWG|DRG)\.?\s*(NO|NUMBER|#)\.?\s*:?$", re.I),
    "revision": re.compile(r"^REV(ISION)?\.?\s*(NO)?\.?\s*:?$", re.I),
    "scale": re.compile(r"^SCALE\s*:?$", re.I),
    "date": re.compile(r"^DATE\s*:?$", re.I),
    "drawing_title": re.compile(r"^(DRAWING\s+)?TITLE\s*:?$", re.I),
    "project": re.compile(r"^PROJECT\s*(NAME)?\s*:?$", re.I),
}


def extract_title_block(texts: list[dict]) -> dict:
    """Prefer block attributes (tagged), then label/value proximity in paper space."""
    fields: dict[str, dict] = {}
    attribs = [t for t in texts if t["entity_type"] == "ATTRIB" and t.get("tag")]
    by_parent: dict[str, list[dict]] = defaultdict(list)
    for a in attribs:
        by_parent[a["source"].get("parent_handle", "")].append(a)
    # rank candidate title-block inserts by number of recognised tags
    best_parent, best_hits = None, 0
    for parent, atts in by_parent.items():
        hits = sum(1 for a in atts if any(rx.search(a["tag"]) for rxs in _TB.values() for rx in rxs))
        paper = any(a["source"]["layout"] != "Model" for a in atts)
        score = hits + (0.5 if paper else 0)
        if score > best_hits:
            best_parent, best_hits = parent, score
    source_kind = None
    if best_parent and best_hits >= 3:
        source_kind = "block_attributes"
        for a in by_parent[best_parent]:
            for key, rxs in _TB.items():
                if key in fields:
                    continue
                if any(rx.search(a["tag"]) for rx in rxs):
                    val = a["clean_text"].strip()
                    fields[key] = {
                        "value": val or None,
                        "reason": None if val else f"attribute {a['tag']} is empty",
                        "kind": "CAD_FACT",
                        "source": {**a["source"], "tag": a["tag"], "block": a.get("block")},
                    }
    # label proximity fallback (inference)
    paper_texts = [t for t in texts if t["source"]["layout"] != "Model" and t.get("insert")]
    for key, rx in LABELS.items():
        if key in fields and fields[key]["value"]:
            continue
        for lab in paper_texts:
            if not rx.match(lab["clean_text"].strip()):
                continue
            lx, ly = lab["insert"][0], lab["insert"][1]
            h = lab.get("height") or 2.5
            best, bd = None, None
            for t in paper_texts:
                if t is lab or t["source"]["layout"] != lab["source"]["layout"]:
                    continue
                dx, dy = t["insert"][0] - lx, t["insert"][1] - ly
                if -h <= dx <= 40 * h and -6 * h <= dy <= h:
                    d = (dx * dx + dy * dy) ** 0.5
                    if bd is None or d < bd:
                        best, bd = t, d
            if best:
                fields[key] = {"value": best["clean_text"].strip(), "reason": None,
                               "kind": "AI_INFERENCE",
                               "evidence": f"text nearest to label '{lab['clean_text']}'",
                               "source": best["source"]}
                break
    for key in TB_FIELDS:
        fields.setdefault(key, {"value": None, "reason": "no title-block attribute or labelled text found",
                                "kind": None, "source": None})
    flags = []
    hay = " ".join(filter(None, [(fields.get("status") or {}).get("value")] +
                          [t["clean_text"] for t in texts if t["source"]["layout"] != "Model"]))
    for flag, pats in STATUS_FLAGS.items():
        for p in pats:
            if re.search(p, hay, re.I):
                flags.append({"flag": flag, "evidence": f"matched /{p}/ in status/paper-space text"})
                break
    return {"source_kind": source_kind or ("label_proximity" if any(
        f.get("kind") == "AI_INFERENCE" for f in fields.values()) else None),
            "fields": fields, "status_flags": flags}


# ------------------------------------------------------------ revisions

REV_FILE_RE = re.compile(r"(?:[_\-\s]|^)(?:REV|R)[_\-\s\.]?([A-Z]|\d{1,3}|[A-Z]\d{1,2})$", re.I)


def filename_revision(stem: str) -> tuple[str, str | None]:
    m = REV_FILE_RE.search(stem)
    if not m:
        return stem, None
    return stem[:m.start()].rstrip("_- ."), m.group(1).upper()


def _rev_key(r: str | None):
    if r is None:
        return (2, "")
    if r.isdigit():
        return (1, f"{int(r):05d}")
    return (0 if r.isalpha() else 1, r)


def detect_revisions(drawings: list[dict]) -> dict:
    """drawings: [{drawing_id, rel_path, sha256, mtime, title_block}]"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for d in drawings:
        base, frev = filename_revision(Path(d["rel_path"]).stem)
        tb = d.get("title_block") or {}
        f = tb.get("fields", {})
        dwg_no = (f.get("drawing_number") or {}).get("value")
        tb_rev = (f.get("revision") or {}).get("value")
        tb_date = (f.get("date") or {}).get("value")
        key = (dwg_no or base).upper()
        groups[key].append({"drawing_id": d["drawing_id"], "rel_path": d["rel_path"],
                            "filename_base": base, "filename_revision": frev,
                            "titleblock_drawing_number": dwg_no, "titleblock_revision": tb_rev,
                            "titleblock_date": tb_date, "modified_utc": d.get("mtime"),
                            "sha256": d.get("sha256")})
    out = []
    contradictions = 0
    for key, members in sorted(groups.items()):
        has_rev_info = any(m["filename_revision"] or m["titleblock_revision"] for m in members)
        if not has_rev_info:
            continue   # same name without revision evidence: reported by discovery, not a series
        issues = []
        for m in members:
            if m["filename_revision"] and m["titleblock_revision"] and \
                    m["filename_revision"].upper() != m["titleblock_revision"].upper():
                issues.append(f"{m['rel_path']}: file name says revision {m['filename_revision']} "
                              f"but title block says {m['titleblock_revision']}")
        by_tb = sorted([m for m in members if m["titleblock_revision"]],
                       key=lambda m: _rev_key(m["titleblock_revision"]))
        by_fn = sorted([m for m in members if m["filename_revision"]],
                       key=lambda m: _rev_key(m["filename_revision"]))
        latest_fn = by_fn[-1]["rel_path"] if by_fn else None
        latest_tb = by_tb[-1]["rel_path"] if by_tb else None
        tb_revs = [m["titleblock_revision"] for m in by_tb]
        if len(tb_revs) != len(set(tb_revs)):
            issues.append(f"title-block revision repeated across files: {tb_revs}")
        if latest_fn and latest_tb and latest_fn != latest_tb:
            issues.append(f"latest by file name ({latest_fn}) differs from latest by title block ({latest_tb})")
        hashes = [m["sha256"] for m in members if m["sha256"]]
        if len(hashes) != len(set(hashes)):
            issues.append("two revisions have identical content (same SHA-256)")
        dated = [m for m in by_tb if m["titleblock_date"]]
        for a, b in zip(dated, dated[1:]):
            if str(a["titleblock_date"]) > str(b["titleblock_date"]):
                issues.append(f"revision {b['titleblock_revision']} is dated before revision "
                              f"{a['titleblock_revision']}")
        contradictions += len(issues)
        latest = latest_tb if not issues else None
        if latest:
            reason = "title-block revision order, no contradictions"
        elif issues:
            reason = "not determined: contradictions must be reviewed"
        else:
            reason = "not determined: no title-block revision values (file names alone are not trusted)"
        out.append({"group": key, "members": members,
                    "latest_by_filename": latest_fn, "latest_by_titleblock": latest_tb,
                    "latest": latest, "latest_reason": reason,
                    "contradictions": issues})
    return {"groups": out, "contradiction_count": contradictions}
