"""Drawing units from multiple independent evidence sources.

Confidence is NOT a guess: it is the fraction of evidence sources that
expressed an opinion and agree with the reported unit.  With no evidence
the unit is "unknown" with confidence 0.  Conflicts are listed explicitly.

Evidence sources
  insunits      $INSUNITS header value (authoritative when non-zero)
  measurement   $MEASUREMENT (0 imperial / 1 metric) - consistency only
  dimensions    displayed dimension text vs. measured geometric distance
  annotation    notes such as "ALL DIMENSIONS IN MM" / "الأبعاد بالمليمتر"
  viewport      paper-space viewport scale vs. title-block "1:N" scale
"""
from __future__ import annotations

import re

from .transforms import INSUNITS_NAME, INSUNITS_TO_M

METRIC = {"mm", "cm", "m", "km", "decimeter"}
IMPERIAL = {"inch", "feet", "yard", "mile"}

NOTE_PATTERNS = [
    (re.compile(r"\b(?:ALL\s+)?(?:DIMENSIONS?|DIMS?|LEVELS?|SIZES?)\b[^.\n]{0,25}\b(?:IN|ARE IN)\s+(MILLIMET(?:RE|ER)S?|MM)\b", re.I), "mm"),
    (re.compile(r"\b(?:ALL\s+)?(?:DIMENSIONS?|DIMS?|LEVELS?|COORDINATES?)\b[^.\n]{0,25}\b(?:IN|ARE IN)\s+(METRES?|METERS?|M)\b", re.I), "m"),
    (re.compile(r"\b(?:ALL\s+)?(?:DIMENSIONS?|DIMS?)\b[^.\n]{0,25}\b(?:IN|ARE IN)\s+(CENTIMET(?:RE|ER)S?|CM)\b", re.I), "cm"),
    (re.compile(r"\b(?:ALL\s+)?(?:DIMENSIONS?|DIMS?)\b[^.\n]{0,25}\b(?:IN|ARE IN)\s+(INCHES|INCH|IN\.)\b", re.I), "inch"),
    (re.compile(r"\b(?:ALL\s+)?(?:DIMENSIONS?|DIMS?)\b[^.\n]{0,25}\b(?:IN|ARE IN)\s+(FEET|FT)\b", re.I), "feet"),
    (re.compile(r"(?:الأبعاد|الابعاد|المقاسات)[^.\n]{0,20}(?:بالمليمتر|بالملم|بالمم)"), "mm"),
    (re.compile(r"(?:الأبعاد|الابعاد|المقاسات|المناسيب)[^.\n]{0,20}(?:بالمتر)"), "m"),
    (re.compile(r"(?:الأبعاد|الابعاد|المقاسات)[^.\n]{0,20}(?:بالسنتيمتر|بالسم)"), "cm"),
]
SCALE_RE = re.compile(r"\b1\s*:\s*(\d{1,5})\b")
NUM_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
UNIT_SUFFIX_RE = re.compile(r"(\d)\s*(mm|cm|m)\b", re.I)

_NAME_TO_M = {"mm": 0.001, "cm": 0.01, "m": 1.0, "inch": 0.0254, "feet": 0.3048}


def _near(a: float, b: float, rel: float = 0.02) -> bool:
    return abs(a - b) <= rel * max(abs(a), abs(b), 1e-12)


def determine_units(header: dict, texts: list[dict], viewports: list[dict] | None = None) -> dict:
    evidence: list[dict] = []
    ins = int(header.get("INSUNITS") or 0)
    ins_name = INSUNITS_NAME.get(ins, f"code {ins}")
    if ins:
        evidence.append({"source": "insunits", "unit": ins_name, "detail": f"INSUNITS={ins}"})
    meas = header.get("MEASUREMENT")
    if meas is not None:
        system = "metric" if int(meas) == 1 else "imperial"
        evidence.append({"source": "measurement", "system": system, "detail": f"MEASUREMENT={meas}"})

    # dimensions: displayed number vs measured distance, with explicit suffix
    dim_votes: dict[str, int] = {}
    dim_examples: list[str] = []
    for t in texts:
        if t.get("entity_type") != "DIMENSION":
            continue
        m = t.get("measurement")
        if not isinstance(m, (int, float)) or m <= 0:
            continue
        shown = t.get("clean_text", "")
        sfx = UNIT_SUFFIX_RE.search(shown)
        nums = NUM_RE.findall(shown)
        if not nums:
            continue
        try:
            v = float(nums[0].replace(",", "."))
        except ValueError:
            continue
        if v <= 0:
            continue
        if sfx:
            # displayed value carries a unit: drawing unit = shown_unit * v / m
            shown_m = v * _NAME_TO_M[sfx.group(2).lower()]
            per_unit = shown_m / m
            for name, f in _NAME_TO_M.items():
                if _near(per_unit, f):
                    dim_votes[name] = dim_votes.get(name, 0) + 1
                    dim_examples.append(f"{t['source']['handle']}: shows '{shown}' for {m:g} units")
                    break
        elif _near(v, m):
            dim_votes["__same_as_display__"] = dim_votes.get("__same_as_display__", 0) + 1
    if dim_votes:
        named = {k: v for k, v in dim_votes.items() if not k.startswith("__")}
        if named:
            best = max(named, key=named.get)
            evidence.append({"source": "dimensions", "unit": best,
                             "detail": f"{named[best]} dimension(s) with explicit unit suffix",
                             "examples": dim_examples[:5]})
        if "__same_as_display__" in dim_votes:
            evidence.append({"source": "dimension_consistency", "unit": None,
                             "detail": f"{dim_votes['__same_as_display__']} dimension(s) display their "
                                       "measured value 1:1 (no DIMLFAC scaling); does not identify the unit"})

    # annotation notes
    for t in texts:
        s = t.get("clean_text", "")
        for rx, unit in NOTE_PATTERNS:
            if rx.search(s):
                evidence.append({"source": "annotation", "unit": unit,
                                 "detail": f"note '{s[:80]}'", "handle": t["source"]["handle"]})
                break

    # viewport scale vs title-block scale "1:N"
    scales = {int(m.group(1)) for t in texts for m in SCALE_RE.finditer(t.get("clean_text", ""))
              if t.get("tag", "") in ("SCALE", None, "") or "SCALE" in (t.get("tag") or "")}
    for vp in viewports or []:
        s = vp.get("scale_paper_per_model")
        if not s:
            continue
        for n in scales:
            # paper is mm: 1 paper mm = n model mm  ->  model unit = mm if s == 1/n
            for name, f in _NAME_TO_M.items():
                if _near(s, (f / 0.001) / n, 0.01):
                    evidence.append({"source": "viewport", "unit": name,
                                     "detail": f"viewport scale {s:.6g} matches title-block 1:{n} with model in {name}"})
                    break

    opinions = [e for e in evidence if e.get("unit")]
    if ins:
        unit = ins_name
        method = "INSUNITS"
    elif opinions:
        votes: dict[str, int] = {}
        for e in opinions:
            votes[e["unit"]] = votes.get(e["unit"], 0) + 1
        unit = max(votes, key=votes.get)
        method = "inferred from non-header evidence (INSUNITS is 0/unitless)"
    else:
        unit = "unitless" if ins == 0 and header.get("INSUNITS") is not None else "unknown"
        method = "no evidence"
    agree = [e for e in opinions if e["unit"] == unit]
    conflicts = [e for e in opinions if e["unit"] != unit]
    sys_ev = next((e for e in evidence if e["source"] == "measurement"), None)
    if sys_ev and unit in METRIC | IMPERIAL:
        expected_sys = "metric" if unit in METRIC else "imperial"
        if sys_ev["system"] != expected_sys:
            conflicts.append({"source": "measurement", "unit": None,
                              "detail": f"MEASUREMENT says {sys_ev['system']} but unit is {unit}"})
    confidence = round(len(agree) / (len(opinions) + (1 if conflicts and not opinions else 0)), 4) \
        if opinions else 0.0
    if unit in ("unknown", "unitless"):
        confidence = 0.0
    return {
        "unit": unit, "confidence": confidence, "method": method,
        "evidence": [e["detail"] for e in evidence], "evidence_detail": evidence,
        "conflicts": [c["detail"] for c in conflicts],
        "confidence_definition": "agreeing evidence sources / evidence sources that state a unit",
        "metres_per_unit": INSUNITS_TO_M.get(ins) if ins else _NAME_TO_M.get(unit),
    }
