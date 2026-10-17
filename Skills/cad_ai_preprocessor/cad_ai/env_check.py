"""PHASE 1 - Machine and AutoCAD environment verification.

Nothing here assumes a path: every executable is discovered, verified to
exist on disk, and the AutoCAD Core Console is exercised with a real
script that must produce a parseable DXF before it is marked VERIFIED.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .statuses import StageStatus
from .coreconsole import run_script

AUTODESK_PROGRAM_ROOTS = [
    Path(r"C:\Program Files\Autodesk"),
    Path(r"C:\Program Files (x86)\Autodesk"),
]
WINDOWS_FONTS = Path(r"C:\Windows\Fonts")
USER_FONTS = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"

MIN_DXF_BYTES = 1024  # a valid small DXF is far larger than this


@dataclass
class CheckResult:
    name: str
    status: StageStatus
    detail: str = ""
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status.value,
            "detail": self.detail,
            "evidence": self.evidence,
        }


@dataclass
class AcadInstall:
    year: str
    root: Path
    acad_exe: Path | None
    coreconsole_exe: Path | None
    source: str  # "registry" | "filesystem"

    def to_dict(self) -> dict:
        return {
            "year": self.year,
            "root": str(self.root),
            "acad_exe": str(self.acad_exe) if self.acad_exe else None,
            "coreconsole_exe": str(self.coreconsole_exe) if self.coreconsole_exe else None,
            "source": self.source,
        }


@dataclass
class EnvironmentReport:
    generated_at: str
    overall: StageStatus
    checks: list[CheckResult]
    acad_installations: list[AcadInstall]
    selected_acad: AcadInstall | None

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at,
            "overall_status": self.overall.value,
            "selected_autocad": self.selected_acad.to_dict() if self.selected_acad else None,
            "autocad_installations": [a.to_dict() for a in self.acad_installations],
            "checks": [c.to_dict() for c in self.checks],
        }

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )


# ---------------------------------------------------------------- helpers

def _ps(args: list[str], timeout: int = 60) -> str:
    """Run powershell with an argument list (never shell-joined)."""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
        return proc.stdout.strip()
    except Exception:
        return ""


def _file_version(path: Path) -> str | None:
    out = _ps([
        f"(Get-Item -LiteralPath '{str(path).replace(chr(39), chr(39)*2)}')"
        ".VersionInfo.ProductVersion"
    ])
    return out or None


def _reg_subkeys(view: int, path: str) -> list[str]:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0,
                            winreg.KEY_READ | view) as key:
            return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def discover_acad_installations() -> list[AcadInstall]:
    """Discover AutoCAD installations from the registry and filesystem."""
    found: dict[str, AcadInstall] = {}

    # Registry: HKLM\SOFTWARE\Autodesk\AutoCAD\Rxx.y\ACAD-xxxx:xxx
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        for release in _reg_subkeys(view, r"SOFTWARE\Autodesk\AutoCAD"):
            for product in _reg_subkeys(view, rf"SOFTWARE\Autodesk\AutoCAD\{release}"):
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        rf"SOFTWARE\Autodesk\AutoCAD\{release}\{product}",
                        0, winreg.KEY_READ | view,
                    ) as key:
                        location, _ = winreg.QueryValueEx(key, "Location")
                except OSError:
                    continue
                root = Path(location)
                acad = root / "acad.exe"
                if acad.is_file():
                    found.setdefault(str(root), AcadInstall(
                        year=_year_from_root(root),
                        root=root,
                        acad_exe=acad,
                        coreconsole_exe=_first_existing(root / "accoreconsole.exe"),
                        source="registry",
                    ))

    # Filesystem scan (covers installs missing from registry).
    for base in AUTODESK_PROGRAM_ROOTS:
        if not base.is_dir():
            continue
        for child in base.iterdir():
            if not child.is_dir():
                continue
            if not re.match(r"(?i)autocad\s+\d{4}", child.name):
                continue
            acad = child / "acad.exe"
            if acad.is_file():
                found.setdefault(str(child), AcadInstall(
                    year=_year_from_root(child),
                    root=child,
                    acad_exe=acad,
                    coreconsole_exe=_first_existing(child / "accoreconsole.exe"),
                    source="filesystem",
                ))
    return sorted(found.values(), key=lambda a: a.year, reverse=True)


def _year_from_root(root: Path) -> str:
    m = re.search(r"(\d{4})", root.name)
    return m.group(1) if m else "unknown"


def _first_existing(path: Path) -> Path | None:
    return path if path.is_file() else None


# ---------------------------------------------------------------- checks

def check_os() -> CheckResult:
    info = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "edition": platform.win32_edition() if hasattr(platform, "win32_edition") else None,
    }
    ok = info["system"] == "Windows"
    return CheckResult(
        "os", StageStatus.VERIFIED if ok else StageStatus.FAILED,
        f"{info['system']} {info['release']} build {info['version']} ({info['machine']})",
        info,
    )


def check_memory() -> CheckResult:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total_gb = round(stat.ullTotalPhys / 2**30, 2)
        avail_gb = round(stat.ullAvailPhys / 2**30, 2)
        status = StageStatus.VERIFIED if total_gb >= 8 else StageStatus.VERIFIED_WITH_WARNINGS
        return CheckResult(
            "memory", status,
            f"total {total_gb} GB, available {avail_gb} GB",
            {"total_gb": total_gb, "available_gb": avail_gb},
        )
    except Exception as exc:
        return CheckResult("memory", StageStatus.REQUIRES_REVIEW,
                           f"could not query memory: {exc!r}")


def check_disk(workspace_drive: str = "D:\\") -> CheckResult:
    try:
        usage = shutil.disk_usage(workspace_drive)
        free_gb = round(usage.free / 2**30, 2)
        status = StageStatus.VERIFIED if free_gb >= 10 else StageStatus.VERIFIED_WITH_WARNINGS
        return CheckResult(
            "disk_space", status,
            f"drive {workspace_drive} free {free_gb} GB",
            {"drive": workspace_drive, "free_gb": free_gb},
        )
    except Exception as exc:
        return CheckResult("disk_space", StageStatus.FAILED, f"disk query failed: {exc!r}")


def check_python() -> CheckResult:
    evidence = {
        "version": platform.python_version(),
        "executable": sys.executable,
        "packages": {},
    }
    missing = []
    for pkg, modname in [
        ("ezdxf", "ezdxf"), ("pydantic", "pydantic"), ("numpy", "numpy"),
        ("shapely", "shapely"), ("networkx", "networkx"), ("rtree", "rtree"),
        ("PySide6", "PySide6"),
    ]:
        try:
            mod = __import__(modname)
            evidence["packages"][pkg] = getattr(mod, "__version__", "installed")
        except Exception:
            evidence["packages"][pkg] = None
            missing.append(pkg)
    status = StageStatus.VERIFIED if not missing else StageStatus.VERIFIED_WITH_WARNINGS
    detail = f"Python {evidence['version']}"
    if missing:
        detail += f"; missing packages: {', '.join(missing)}"
    return CheckResult("python", status, detail, evidence)


def check_dotnet() -> CheckResult:
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
        ) as key:
            release, _ = winreg.QueryValueEx(key, "Release")
            version, _ = winreg.QueryValueEx(key, "Version")
        # 533325+ => .NET 4.8.1, 528040+ => 4.8, 461808+ => 4.7.2 ...
        friendly = (".NET Framework 4.8.1" if release >= 533320
                    else ".NET Framework 4.8" if release >= 528040
                    else f".NET Framework (release {release})")
        return CheckResult(
            "dotnet_framework", StageStatus.VERIFIED,
            f"{friendly} (v{version})",
            {"release": release, "version": version},
        )
    except OSError as exc:
        return CheckResult("dotnet_framework", StageStatus.FAILED,
                           f"registry lookup failed: {exc!r}")


def check_autocad_required(installs: list[AcadInstall]) -> tuple[AcadInstall | None, list[CheckResult]]:
    """Select the newest AutoCAD >= 2027 if present, else newest available."""
    checks: list[CheckResult] = []
    if not installs:
        checks.append(CheckResult(
            "autocad", StageStatus.FAILED,
            "no AutoCAD installation discovered in registry or Program Files",
        ))
        return None, checks

    preferred = next((a for a in installs if a.year >= "2027"), None) or installs[0]
    sel = preferred

    checks.append(CheckResult(
        "autocad_selection", StageStatus.VERIFIED,
        f"selected AutoCAD {sel.year} at {sel.root} (source: {sel.source})",
        sel.to_dict(),
    ))

    acad = sel.acad_exe
    if acad and acad.is_file():
        ver = _file_version(acad)
        checks.append(CheckResult(
            "acad_exe", StageStatus.VERIFIED,
            f"acad.exe exists, product version {ver or 'unknown'}",
            {"path": str(acad), "product_version": ver},
        ))
    else:
        checks.append(CheckResult("acad_exe", StageStatus.FAILED,
                                  f"acad.exe missing under {sel.root}"))

    cc = sel.coreconsole_exe
    if cc and cc.is_file():
        ver = _file_version(cc)
        checks.append(CheckResult(
            "core_console_exe", StageStatus.VERIFIED,
            f"accoreconsole.exe exists, product version {ver or 'unknown'}",
            {"path": str(cc), "product_version": ver},
        ))
    else:
        checks.append(CheckResult("core_console_exe", StageStatus.FAILED,
                                  f"accoreconsole.exe missing under {sel.root}"))

    assemblies = ["AcMgd.dll", "AcDbMgd.dll", "AcCoreMgd.dll", "accoremgd.dll"]
    present = {a: (sel.root / a).is_file() for a in assemblies}
    if all(present.values()):
        checks.append(CheckResult(
            "acad_net_assemblies", StageStatus.VERIFIED,
            "all required AutoCAD .NET assemblies present", present,
        ))
    else:
        missing = [a for a, ok in present.items() if not ok]
        checks.append(CheckResult(
            "acad_net_assemblies", StageStatus.VERIFIED_WITH_WARNINGS,
            f"missing assemblies: {', '.join(missing)}", present,
        ))
    return sel, checks


def check_fonts(sel: AcadInstall | None) -> CheckResult:
    evidence: dict = {}
    shx_count = 0
    if sel is not None:
        fonts_dir = sel.root / "Fonts"
        if fonts_dir.is_dir():
            shx = list(fonts_dir.glob("*.shx"))
            shx_count = len(shx)
            evidence["shx_dir"] = str(fonts_dir)
            evidence["shx_count"] = shx_count
    ttf_count = len(list(WINDOWS_FONTS.glob("*.ttf"))) + len(list(WINDOWS_FONTS.glob("*.ttc"))) \
        if WINDOWS_FONTS.is_dir() else 0
    otf_count = len(list(WINDOWS_FONTS.glob("*.otf"))) if WINDOWS_FONTS.is_dir() else 0
    user_fonts = len(list(USER_FONTS.glob("*.*"))) if USER_FONTS.is_dir() else 0
    evidence.update({"windows_ttf_ttc": ttf_count, "windows_otf": otf_count,
                     "user_fonts": user_fonts})
    ok = shx_count > 0 and ttf_count > 0
    return CheckResult(
        "fonts", StageStatus.VERIFIED if ok else StageStatus.VERIFIED_WITH_WARNINGS,
        f"SHX={shx_count}, Windows TTF/TTC={ttf_count}, OTF={otf_count}, user fonts={user_fonts}",
        evidence,
    )


def check_plotters(sel: AcadInstall | None) -> list[CheckResult]:
    checks: list[CheckResult] = []
    # AutoCAD PC3 search: user profile plotters dir + install dir.
    pc3_dirs = []
    appdata = Path(os.environ.get("APPDATA", ""))
    if sel is not None and appdata.is_dir():
        for cand in appdata.glob("Autodesk/AutoCAD*/R*/enu/Plotters"):
            if cand.is_dir():
                pc3_dirs.append(cand)
        inst_plot = sel.root / "Plotters"
        if inst_plot.is_dir():
            pc3_dirs.append(inst_plot)
    pc3_files = []
    for d in pc3_dirs:
        pc3_files.extend(d.glob("*.pc3"))
    pdf_pc3 = [p for p in pc3_files if "pdf" in p.name.lower()]
    checks.append(CheckResult(
        "pc3_plotters",
        StageStatus.VERIFIED if pc3_files else StageStatus.VERIFIED_WITH_WARNINGS,
        f"{len(pc3_files)} PC3 files in {len(pc3_dirs)} plotter dirs "
        f"({len(pdf_pc3)} PDF-capable)",
        {
            "plotter_dirs": [str(d) for d in pc3_dirs],
            "pc3_count": len(pc3_files),
            "pdf_pc3": [p.name for p in pdf_pc3],
        },
    ))
    printers_raw = _ps(["(Get-Printer | Select-Object -ExpandProperty Name) -join ';'"])
    printers = [p for p in printers_raw.split(";") if p] if printers_raw else []
    pdf_printers = [p for p in printers if "pdf" in p.lower()]
    checks.append(CheckResult(
        "windows_pdf_printer", StageStatus.VERIFIED,
        f"{len(pdf_printers)} Windows PDF printers ({', '.join(pdf_printers) or 'none'}); "
        "not required - PDFs are produced by AutoCAD's DWG To PDF.pc3",
        {"printers": printers, "pdf_printers": pdf_printers},
    ))
    return checks


MEDIA_NAME_RE = re.compile(r'"([^"]+\((?:[\d.]+) x (?:[\d.]+) (?:MM|Inches)\))"')


def check_pdf_plotter(sel: AcadInstall | None, timeout_s: int = 240) -> CheckResult:
    """Plot a real PDF with DWG To PDF.pc3 and read back the media list.

    VERIFIED only if the PDF opens, has one page of the requested size and
    is not blank, and the plotter reports its media names."""
    if sel is None or not sel.coreconsole_exe:
        return CheckResult("pdf_plotter", StageStatus.FAILED, "no accoreconsole.exe available")
    from .pdf_check import validate_pdf
    work = Path(tempfile.mkdtemp(prefix="cadaip_pdf_"))
    pdf = work / "smoke.pdf"
    script = ["FILEDIA", "0", "CMDDIA", "0", "BACKGROUNDPLOT", "0",
              "_LINE", "0,0", "100,100", "", "_CIRCLE", "50,50", "30",
              "-PLOT", "Y", "Model", "DWG To PDF.pc3", "?",
              "ISO full bleed A4 (297.00 x 210.00 MM)", "M", "L", "N", "E", "F", "C",
              "Y", ".", "Y", "A", str(pdf), "N", "Y"]
    run = run_script(sel.coreconsole_exe, script, work_dir=work, timeout_s=timeout_s,
                     expected_outputs=[pdf])
    media = sorted(set(MEDIA_NAME_RE.findall(run.stdout)))
    ev = {"returncode": run.returncode, "media_count": len(media), "media": media,
          "pdf": str(pdf)}
    if not run.ok:
        ev["stdout_tail"] = run.stdout[-1500:]
        return CheckResult("pdf_plotter", StageStatus.FAILED, f"plot failed: {run.error}", ev)
    v = validate_pdf(pdf, 1, (297.0, 210.0))
    ev["pdf_validation"] = v
    if v["status"] != "VERIFIED":
        return CheckResult("pdf_plotter", StageStatus.FAILED,
                           f"PDF produced but failed validation: {v['suspicious'] or v['checks']}", ev)
    if not media:
        return CheckResult("pdf_plotter", StageStatus.VERIFIED_WITH_WARNINGS,
                           "PDF verified but media list could not be read; built-in list used", ev)
    return CheckResult("pdf_plotter", StageStatus.VERIFIED,
                       f"DWG To PDF.pc3 produced a valid A4 PDF; {len(media)} media sizes available", ev)


def check_probe_lisp() -> CheckResult:
    """The AutoLISP probe is an essential asset: every DWG probe fails with an
    INTERNAL_ERROR if it is missing (e.g. a partial copy of the repository),
    so fail fast here with one clear message instead."""
    from .acad_session import LISP_DIR
    p = LISP_DIR / "probe.lsp"
    if p.is_file() and p.stat().st_size > 1000:
        return CheckResult("probe_lisp", StageStatus.VERIFIED,
                           f"probe.lsp present ({p.stat().st_size} bytes)", {"path": str(p)})
    return CheckResult("probe_lisp", StageStatus.FAILED,
                       "cad_ai/lisp/probe.lsp is missing or empty - the repository copy is "
                       "incomplete; restore probe.lsp (it is also in the PyInstaller bundle "
                       "_internal/cad_ai/lisp/)", {"path": str(p)})


def check_workspace() -> CheckResult:
    try:
        tmp = Path(tempfile.mkdtemp(prefix="cadaip_ws_"))
        probe = tmp / "probe.bin"
        payload = os.urandom(4096)
        probe.write_bytes(payload)
        ok = probe.read_bytes() == payload
        probe.unlink()
        tmp.rmdir()
        return CheckResult(
            "temp_workspace", StageStatus.VERIFIED if ok else StageStatus.FAILED,
            "temp workspace read/write verified" if ok else "data mismatch in temp workspace",
            {"tempfile_dir": tempfile.gettempdir()},
        )
    except Exception as exc:
        return CheckResult("temp_workspace", StageStatus.FAILED, f"temp workspace failed: {exc!r}")


def check_coreconsole_smoke(sel: AcadInstall | None, timeout_s: int = 240) -> CheckResult:
    """Run a real Core Console job: draw entities, DXFOUT, parse with ezdxf.

    VERIFIED only if the DXF exists, exceeds the size threshold, parses,
    and contains exactly the entities the script created.
    """
    if sel is None or not sel.coreconsole_exe:
        return CheckResult("core_console_smoke", StageStatus.FAILED,
                           "no accoreconsole.exe available")
    try:
        import ezdxf
    except Exception as exc:
        return CheckResult("core_console_smoke", StageStatus.FAILED,
                           f"ezdxf unavailable: {exc!r}")

    work = Path(tempfile.mkdtemp(prefix="cadaip_smoke_"))
    dxf_out = work / "smoke_out"  # DXFOUT appends .dxf
    script = [
        "-LAYER", "M", "SMOKE_LAYER", "",      # make a layer
        "_LINE", "0,0", "100,100", "",          # 1 line
        "_CIRCLE", "50,50", "25",               # 1 circle
        "_TEXT", "10,10", "5", "0", "SMOKE",    # 1 text
        "DXFOUT", str(dxf_out), "16",           # export ASCII DXF, 16 decimals
    ]
    run = run_script(sel.coreconsole_exe, script, work_dir=work,
                     timeout_s=timeout_s,
                     expected_outputs=[dxf_out.with_suffix(".dxf")])
    dxf_path = dxf_out.with_suffix(".dxf")
    evidence = {
        "returncode": run.returncode,
        "elapsed_s": round(run.elapsed_s, 2),
        "script": str(run.script_path) if run.script_path else None,
        "dxf": str(dxf_path),
    }
    if run.error:
        evidence["stdout_tail"] = run.stdout[-2000:]
        return CheckResult("core_console_smoke", StageStatus.FAILED,
                           f"core console run failed: {run.error}", evidence)
    try:
        size = dxf_path.stat().st_size
        evidence["dxf_bytes"] = size
        if size < MIN_DXF_BYTES:
            return CheckResult("core_console_smoke", StageStatus.FAILED,
                               f"DXF too small ({size} bytes)", evidence)
        doc = ezdxf.readfile(dxf_path)
        msp = doc.modelspace()
        counts: dict[str, int] = {}
        for e in msp:
            counts[e.dxftype()] = counts.get(e.dxftype(), 0) + 1
        evidence["entities"] = counts
        evidence["dxf_version"] = doc.dxfversion
        evidence["acad_release"] = doc.acad_release
        layers = [l.dxf.name for l in doc.layers]
        evidence["layers"] = layers
        expected = {"LINE": 1, "CIRCLE": 1, "TEXT": 1}
        mismatches = {k: v for k, v in expected.items()
                      if counts.get(k, 0) != v}
        if "SMOKE_LAYER" not in layers:
            mismatches["LAYER"] = "SMOKE_LAYER missing"
        if mismatches:
            return CheckResult(
                "core_console_smoke", StageStatus.FAILED,
                f"DXF fidelity mismatch: {mismatches} (got {counts})", evidence)
        return CheckResult(
            "core_console_smoke", StageStatus.VERIFIED,
            f"Core Console produced valid DXF ({size} bytes, "
            f"version {evidence['dxf_version']}, entities {counts}) "
            f"in {evidence['elapsed_s']}s",
            evidence)
    except Exception as exc:
        return CheckResult("core_console_smoke", StageStatus.FAILED,
                           f"DXF validation failed: {exc!r}", evidence)


# ---------------------------------------------------------------- driver

def run_environment_check(workspace_drive: str = "D:\\",
                          run_smoke_test: bool = True,
                          require_year: str = "2027") -> EnvironmentReport:
    checks: list[CheckResult] = []
    checks.append(check_os())
    checks.append(check_memory())
    checks.append(check_disk(workspace_drive))
    checks.append(check_python())
    checks.append(check_dotnet())

    installs = discover_acad_installations()
    sel, acad_checks = check_autocad_required(installs)
    checks.extend(acad_checks)
    checks.append(check_fonts(sel))
    checks.extend(check_plotters(sel))
    checks.append(check_workspace())
    checks.append(check_probe_lisp())
    if run_smoke_test:
        checks.append(check_coreconsole_smoke(sel))
        checks.append(check_pdf_plotter(sel))

    from .statuses import worst
    overall = worst([c.status for c in checks])
    return EnvironmentReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall=overall,
        checks=checks,
        acad_installations=installs,
        selected_acad=sel,
    )


def format_report(report: EnvironmentReport) -> str:
    lines = [f"ENVIRONMENT CHECK  {report.generated_at}", "=" * 60]
    for c in report.checks:
        lines.append(f"{c.name:<24} {c.status.value:<24} {c.detail}")
    lines.append("=" * 60)
    lines.append(f"OVERALL: {report.overall.value}")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = run_environment_check()
    print(format_report(rep))
    out = Path("environment_report.json")
    rep.save(out)
    print(f"\nreport written: {out.resolve()}")
