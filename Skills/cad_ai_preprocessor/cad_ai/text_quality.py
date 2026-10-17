"""Text cleaning (RAW_VALUE -> CLEAN_VALUE) and text quality validation.

RAW values are always preserved exactly; CLEAN values are derived.  Every
quality problem is recorded per text object with its handle so nothing is
"lost quietly" - a garbled label is reported, never repaired in place.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from ezdxf.tools.text import plain_mtext, plain_text

UNICODE_ESC_RE = re.compile(r"\\U\+([0-9A-Fa-f]{4})")
MBCS_ESC_RE = re.compile(r"\\M\+([0-9A-Fa-f])([0-9A-Fa-f]{4})")
ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
ARABIC_PRES_RE = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
# UTF-8 Arabic bytes mis-decoded as cp1252 produce these lead characters
MOJIBAKE_RE = re.compile(r"(?:[\u00D8\u00D9\u00DA\u00DB][\u0080-\u00BF\u0152\u0153\u0160\u0161\u0178\u017D\u017E\u0192\u02C6\u02DC\u2013-\u203A\u20AC\u2122]){2,}")
LATIN_MOJIBAKE_RE = re.compile(r"Ã[\u0080-\u00BF]")
QMARK_RUN_RE = re.compile(r"\?{3,}")
CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


def decode_escapes(s: str) -> str:
    s = UNICODE_ESC_RE.sub(lambda m: chr(int(m.group(1), 16)), s)
    return s


def clean_text(raw: str, entity_type: str) -> str:
    """Derive CLEAN_VALUE: formatting codes removed, special codes resolved.

    MTEXT paragraph breaks (\\P) become newlines; TEXT %%c/%%d/%%p become
    the symbols they display (diameter, degree, plus/minus).
    """
    if raw is None:
        return ""
    s = decode_escapes(raw)
    if entity_type in ("MTEXT", "MULTILEADER", "DIMENSION"):
        s = plain_mtext(s, split=False)
    else:
        s = plain_text(s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return s.strip()


def try_repair_mojibake(s: str) -> str | None:
    """If s looks like UTF-8 read as cp1252, return the repaired candidate."""
    try:
        cand = s.encode("cp1252", errors="strict").decode("utf-8", errors="strict")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return None
    return cand if cand != s else None


@dataclass
class TextIssue:
    code: str
    detail: str


def assess(raw: str, clean: str) -> list[TextIssue]:
    issues: list[TextIssue] = []
    if not clean.strip():
        issues.append(TextIssue("EMPTY_TEXT", "text object contains no visible characters"))
        return issues
    if "\ufffd" in raw:
        issues.append(TextIssue("REPLACEMENT_CHARACTER", "contains U+FFFD (characters lost during encoding)"))
    if QMARK_RUN_RE.search(raw) and not ARABIC_RE.search(raw):
        issues.append(TextIssue("QUESTION_MARK_RUN",
                                "contains '???' runs, typical of characters that could not be encoded"))
    if MOJIBAKE_RE.search(raw) or LATIN_MOJIBAKE_RE.search(raw):
        rep = try_repair_mojibake(raw)
        issues.append(TextIssue("GARBLED_ENCODING",
                                "UTF-8 text decoded with a single-byte code page"
                                + (f"; probable original: {rep[:80]!r}" if rep else "")))
    if ARABIC_PRES_RE.search(raw):
        issues.append(TextIssue("ARABIC_PRESENTATION_FORMS",
                                "Arabic stored as visual presentation forms (pre-shaped, possibly "
                                "reversed); NFKC: " + unicodedata.normalize("NFKC", raw)[:80]))
    if UNICODE_ESC_RE.search(clean) or MBCS_ESC_RE.search(raw):
        issues.append(TextIssue("UNRESOLVED_ESCAPE", "contains \\U+ or \\M+ escapes that were not decoded"))
    if CONTROL_RE.search(clean):
        issues.append(TextIssue("CONTROL_CHARACTERS", "contains non-printing control characters"))
    return issues


# ------------------------------------------------------------- fonts

def font_search_dirs(acad_root: Path | None, project_root: Path | None,
                     drawing_dir: Path | None) -> list[Path]:
    dirs: list[Path] = []
    if drawing_dir:
        dirs.append(drawing_dir)
    if project_root:
        dirs.append(project_root)
    if acad_root:
        dirs += [acad_root / "Fonts", acad_root / "Support"]
    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    dirs.append(win)
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
    dirs.append(local)
    appdata = Path(os.environ.get("APPDATA", ""))
    dirs += list(appdata.glob("Autodesk/AutoCAD*/R*/enu/Support"))
    return [d for d in dirs if d.is_dir()]


class FontIndex:
    def __init__(self, dirs: list[Path], project_files: list[Path] | None = None):
        self.names: dict[str, Path] = {}
        for d in dirs:
            try:
                for p in d.iterdir():
                    if p.suffix.lower() in (".shx", ".ttf", ".ttc", ".otf"):
                        self.names.setdefault(p.name.lower(), p)
            except OSError:
                continue
        for p in project_files or []:
            if p.suffix.lower() in (".shx", ".ttf", ".ttc", ".otf"):
                self.names.setdefault(p.name.lower(), p)

    def find(self, font: str) -> Path | None:
        if not font:
            return None
        name = Path(font.replace("\\", "/")).name.lower()
        if name in self.names:
            return self.names[name]
        if "." not in name:
            for ext in (".shx", ".ttf"):
                if name + ext in self.names:
                    return self.names[name + ext]
        return None


@dataclass
class StyleFontStatus:
    style: str
    font: str
    bigfont: str
    font_found: str | None
    bigfont_found: str | None
    missing: list[str] = field(default_factory=list)


def check_styles(styles: list[dict], index: FontIndex) -> list[StyleFontStatus]:
    out = []
    for s in styles:
        if s.get("flags", 0) & 1:      # shape file entry, not a text style
            continue
        font, big = s.get("font") or "", s.get("bigfont") or ""
        ff = index.find(font) if font else None
        bf = index.find(big) if big else None
        miss = []
        if font and ff is None:
            miss.append(font)
        if big and bf is None:
            miss.append(big)
        out.append(StyleFontStatus(s["name"], font, big, str(ff) if ff else None,
                                   str(bf) if bf else None, miss))
    return out
