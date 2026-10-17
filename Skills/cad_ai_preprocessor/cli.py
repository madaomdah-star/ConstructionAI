"""Command-line entry point.

  python cli.py run <project_folder> [--out DIR] [--workers N] [--files a.dwg b.dwg] [--no-pdf] [--no-resume]
  python cli.py selftest [--out DIR]
  python cli.py gui
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _print_event(ev: dict) -> None:
    t = ev.get("type")
    if t == "stage":
        print(f"[stage] {ev['stage']:<20} {ev['status']}" + (f"  ({ev.get('detail')})" if ev.get("detail") else ""),
              flush=True)
    elif t == "drawing" and ev.get("progress"):
        i, n, what = ev["progress"]
        print(f"  [{what} {i}/{n}] {ev['rel_path']}: {ev.get('status') or ev.get('columns')}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cad-ai-preprocessor")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="ANALYZE & PREPARE FOR AI")
    r.add_argument("root")
    r.add_argument("--out")
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--files", nargs="*")
    r.add_argument("--no-pdf", action="store_true")
    r.add_argument("--no-previews", action="store_true")
    r.add_argument("--no-resume", action="store_true")
    r.add_argument("--timeout", type=int, default=1800)
    s = sub.add_parser("selftest", help="RUN SELF TEST")
    s.add_argument("--out")
    sub.add_parser("gui")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        from cad_ai.pipeline import Config, Pipeline
        cfg = Config(project_root=Path(a.root), selected_files=[Path(f) for f in a.files] if a.files else None,
                     output_dir=Path(a.out) if a.out else None, workers=a.workers, make_pdf=not a.no_pdf,
                     previews=not a.no_previews, resume=not a.no_resume, timeout_s=a.timeout)
        res = Pipeline(cfg, progress=_print_event).run()
        print("\n" + "=" * 70)
        print(json.dumps(res["dashboard"], indent=2, ensure_ascii=False))
        print(f"\n{res['verdict']}\nreport: {res['report']}")
        return 0 if res["verdict"].startswith("PROJECT READY") else 2
    if a.cmd == "selftest":
        from cad_ai.selftest import run_selftest
        rep = run_selftest(Path(a.out) if a.out else None, print_fn=print)
        return 0 if rep["system_status"] == "READY" else 2
    if a.cmd == "gui":
        from cad_ai.gui.app import main as gui_main
        return gui_main()
    return 1


if __name__ == "__main__":
    sys.exit(main())
