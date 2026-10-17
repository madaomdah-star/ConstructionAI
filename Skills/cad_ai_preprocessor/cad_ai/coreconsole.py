"""AutoCAD Core Console runner.

Wraps accoreconsole.exe with script files.  Every invocation returns a
structured result; a zero exit code alone is never treated as success —
callers must validate the produced artefacts.
"""
from __future__ import annotations

import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path


def _decode_console(data: bytes) -> str:
    """accoreconsole.exe writes UTF-16-LE; plain pipes may mix encodings."""
    if not data:
        return ""
    sample = data[:1024]
    if b"\x00" in sample or sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        for enc in ("utf-16", "utf-16-le"):
            try:
                return data.decode(enc, errors="replace").replace("\x00", "")
            except Exception:
                continue
    return data.decode("utf-8", errors="replace")


@dataclass
class CoreConsoleRun:
    ok: bool
    returncode: int | None
    elapsed_s: float
    stdout: str
    stderr: str
    script_path: Path | None = None
    error: str | None = None
    produced_files: list[Path] = field(default_factory=list)


def run_script(
    accoreconsole: Path,
    script_lines: list[str],
    *,
    input_drawing: Path | None = None,
    work_dir: Path | None = None,
    timeout_s: int = 300,
    language: str = "en-US",
    expected_outputs: list[Path] | None = None,
    readonly: bool = False,
) -> CoreConsoleRun:
    """Run accoreconsole.exe with a generated .scr file.

    ``expected_outputs`` are validated for existence (and non-emptiness)
    after the run; the run is only ``ok`` when the process succeeded AND
    all expected outputs exist and are non-empty.
    """
    exe = Path(accoreconsole)
    if not exe.is_file():
        return CoreConsoleRun(
            ok=False, returncode=None, elapsed_s=0.0, stdout="", stderr="",
            error=f"accoreconsole.exe not found: {exe}",
        )

    # mkdtemp (not TemporaryDirectory) so produced outputs outlive this call;
    # the caller owns cleanup of the work dir.
    if work_dir is None:
        work_dir = Path(tempfile.mkdtemp(prefix="cadaip_cc_"))
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    script_path = work_dir / "job.scr"
    # Core console scripts: one command per line; trailing blank lines act as Enter.
    script_text = "\n".join(script_lines) + "\n"
    script_path.write_text(script_text, encoding="ascii", errors="strict")

    cmd = [str(exe)]
    if input_drawing is not None:
        cmd += ["/i", str(input_drawing)]
    cmd += ["/s", str(script_path), "/l", language]
    if readonly:
        cmd.append("/readonly")

    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=timeout_s, cwd=str(work_dir),
        )
        elapsed = time.perf_counter() - started
        stdout = _decode_console(proc.stdout or b"")
    except subprocess.TimeoutExpired as exc:
        elapsed = time.perf_counter() - started
        return CoreConsoleRun(
            ok=False, returncode=None, elapsed_s=elapsed,
            stdout=_decode_console(exc.stdout or b""),
            stderr=_decode_console(exc.stderr or b""),
            script_path=script_path,
            error=f"accoreconsole timed out after {timeout_s}s",
        )
    except Exception as exc:  # e.g. OSError: executable cannot start
        elapsed = time.perf_counter() - started
        return CoreConsoleRun(
            ok=False, returncode=None, elapsed_s=elapsed,
            stdout="", stderr="", script_path=script_path,
            error=f"failed to launch accoreconsole: {exc!r}",
        )

    try:
        (work_dir / "console.log").write_text(stdout, encoding="utf-8")
    except OSError:
        pass

    produced: list[Path] = []
    missing: list[str] = []
    for out in expected_outputs or []:
        out = Path(out)
        if out.is_file() and out.stat().st_size > 0:
            produced.append(out)
        else:
            missing.append(str(out))

    run = CoreConsoleRun(
        ok=proc.returncode == 0 and not missing,
        returncode=proc.returncode, elapsed_s=elapsed,
        stdout=stdout, stderr=_decode_console(proc.stderr or b""),
        script_path=script_path, produced_files=produced,
    )
    if proc.returncode != 0:
        run.error = f"accoreconsole exited with code {proc.returncode}"
    elif missing:
        run.ok = False
        run.error = "expected outputs missing or empty: " + "; ".join(missing)
    return run
