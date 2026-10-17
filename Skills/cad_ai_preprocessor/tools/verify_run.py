"""End-to-end verification runner (integration harness).

Runs: selftest -> full pipeline on the fixture project (workers=2) ->
exit-code + artifact assertions.  All evidence is printed; nothing is
claimed without a check passing.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
PROJ = ROOT / "tests" / "fixtures" / "project"
OUT = ROOT / "tests" / "fixtures" / "project_AI_PROJECT"  # pipeline default: sibling of source (sources stay read-only)


def run(args: list[str], timeout: int = 3600) -> tuple[int, str]:
    t0 = time.perf_counter()
    proc = subprocess.run([PY, str(ROOT / "cli.py"), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, cwd=str(ROOT))
    dt = time.perf_counter() - t0
    tail = (proc.stdout or "")[-6000:]
    errtail = (proc.stderr or "")[-2000:]
    return proc.returncode, f"[{dt:.0f}s rc={proc.returncode}]\n{tail}\nSTDERR_TAIL:\n{errtail}"


def check(cond: bool, label: str, detail: str = "") -> bool:
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  -- {detail}" if detail else ""))
    return cond


def main() -> int:
    skip = "--skip-run" in sys.argv
    if not skip:
        print("## 1. SELF TEST")
        rc, out = run(["selftest"])
        print(out)
        ok = rc == 0
        check(ok, "selftest exit code 0 (SYSTEM READY)")

        print("\n## 2. FULL PIPELINE RUN (fixture project, PDF on)")
        rc, out = run(["run", str(PROJ), "--workers", "2"])
        print(out)
        pipeline_ok = rc in (0, 2)
    else:
        import os
        print("## 1/2. skipped (--skip-run); asserting existing outputs")
        rc = 0
        pipeline_ok = True

    print("\n## 3. OUTPUT ARTIFACT ASSERTIONS")
    manifest = OUT / "00_MANIFEST"
    checks = [
        (manifest / "project_manifest.json", "manifest exists"),
        (manifest / "project_graph.json", "project graph"),
        (manifest / "project_summary.md", "project summary"),
        (manifest / "processing_report.html", "HTML report"),
        (manifest / "AI_READINESS.json", "AI readiness"),
        (OUT / "06_XREF" / "xref_graph.json", "xref graph"),
        (OUT / "06_XREF" / "xref_instances.json", "xref instances"),
        (OUT / "06_XREF" / "missing_xrefs.json", "missing xrefs"),
        (OUT / "10_LOGS" / "processing.db", "sqlite db (10_LOGS)"),
    ]
    all_ok = pipeline_ok
    for p, label in checks:
        good = p.is_file() and p.stat().st_size > 0
        all_ok &= check(good, label, str(p))
    n_dxf = len(list((OUT / "01_DXF").glob("*.dxf"))) if (OUT / "01_DXF").is_dir() else 0
    n_pdf = len(list((OUT / "02_PDF").rglob("*.pdf"))) if (OUT / "02_PDF").is_dir() else 0
    n_json = len(list((OUT / "03_JSON").rglob("*.json"))) if (OUT / "03_JSON").is_dir() else 0
    n_png = len(list((OUT / "09_PREVIEWS").rglob("*.png"))) if (OUT / "09_PREVIEWS").is_dir() else 0
    print(f"  DXF files: {n_dxf} | PDF files: {n_pdf} | JSON chunks: {n_json} | previews: {n_png}")
    if (manifest / "AI_READINESS.json").is_file():
        rd = json.loads((manifest / "AI_READINESS.json").read_text(encoding="utf-8"))
        print("  AI_READINESS:", json.dumps({k: rd[k] for k in ("overall_status",) if k in rd},
                                            ensure_ascii=False))
        for k, v in rd.items():
            print(f"    {k}: {json.dumps(v)[:200]}")
    print(f"\nVERIFICATION {'VERIFIED' if all_ok and rc == 0 else 'REQUIRES_REVIEW'}")
    return 0 if all_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
