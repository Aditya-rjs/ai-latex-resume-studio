"""Local Tectonic LaTeX-to-PDF compiler (strictly isolated from any AI calls)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class CompileResult:
    """Result from compiling working_tex locally via Tectonic."""

    success: bool
    pdf_bytes: Optional[bytes]
    log: str
    errors: list[str]
    duration_ms: int


def resolve_tectonic_binary(tectonic_path: str = "tectonic") -> Optional[str]:
    """Locate the tectonic binary on PATH or as an explicit file path."""
    candidate = Path(tectonic_path)
    if candidate.is_file():
        return str(candidate)
    return shutil.which(tectonic_path)


def extract_error_lines(log_text: str) -> list[str]:
    """Extract concise, readable error lines from Tectonic stdout/stderr output."""
    errors: list[str] = []
    for raw_line in log_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lower = line.lower()
        if (
            lower.startswith("error:")
            or line.startswith("!")
            or lower.startswith("caused by:")
            or "undefined control sequence" in lower
            or "missing $ inserted" in lower
            or "runaway argument" in lower
        ):
            if line not in errors:
                errors.append(line)
    return errors


def compile_latex_to_pdf(
    tex_source: str,
    tectonic_path: str = "tectonic",
    timeout_seconds: int = 45,
) -> CompileResult:
    """Compile LaTeX source into PDF bytes inside an isolated temporary directory."""
    start = time.perf_counter()

    if not tex_source.strip():
        return CompileResult(
            success=False,
            pdf_bytes=None,
            log="Cannot compile empty LaTeX buffer.",
            errors=["Cannot compile empty LaTeX buffer."],
            duration_ms=0,
        )

    binary = resolve_tectonic_binary(tectonic_path)
    if binary is None:
        elapsed = int((time.perf_counter() - start) * 1000)
        msg = (
            f"Tectonic binary ('{tectonic_path}') was not found on PATH. "
            "Install Tectonic (see README.md) to compile PDFs locally."
        )
        return CompileResult(
            success=False,
            pdf_bytes=None,
            log=msg,
            errors=[msg],
            duration_ms=elapsed,
        )

    with tempfile.TemporaryDirectory(prefix="latex_tailor_") as tmpdir:
        tmp_path = Path(tmpdir)
        tex_file = tmp_path / "resume.tex"
        pdf_file = tmp_path / "resume.pdf"
        tex_file.write_text(tex_source, encoding="utf-8")

        try:
            proc = subprocess.run(
                [binary, "--outdir", str(tmp_path), str(tex_file)],
                cwd=str(tmp_path),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed = int((time.perf_counter() - start) * 1000)
            partial_log = "\n".join(
                part for part in (exc.stdout or "", exc.stderr or "") if part
            ).strip()
            timeout_msg = f"Tectonic compilation timed out after {timeout_seconds}s."
            full_log = f"{partial_log}\n{timeout_msg}".strip()
            return CompileResult(
                success=False,
                pdf_bytes=None,
                log=full_log,
                errors=[timeout_msg],
                duration_ms=elapsed,
            )

        elapsed = int((time.perf_counter() - start) * 1000)
        combined_log = "\n".join(
            part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()
        )
        errors = extract_error_lines(combined_log)

        if proc.returncode == 0 and pdf_file.is_file():
            return CompileResult(
                success=True,
                pdf_bytes=pdf_file.read_bytes(),
                log=combined_log or "Compiled successfully with Tectonic.",
                errors=[],
                duration_ms=elapsed,
            )

        if not errors:
            errors = [
                f"Tectonic exited with status {proc.returncode}."
                + (" No PDF was produced." if not pdf_file.is_file() else "")
            ]

        return CompileResult(
            success=False,
            pdf_bytes=None,
            log=combined_log or errors[0],
            errors=errors,
            duration_ms=elapsed,
        )
