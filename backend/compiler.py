"""Local LaTeX-to-PDF compiler using Tectonic with TeX Live fallback (zero AI calls)."""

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
    """Result from compiling working_tex locally."""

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


def resolve_texlive_binary(tex_source: str) -> Optional[str]:
    """Pick xelatex for fontspec/unicode-math documents, otherwise pdflatex."""
    uses_xetex = "\\usepackage{fontspec}" in tex_source or "\\setmainfont" in tex_source
    preferred = ("xelatex", "pdflatex") if uses_xetex else ("pdflatex", "xelatex")
    for name in preferred:
        found = shutil.which(name)
        if found:
            return found
    return None


def extract_error_lines(log_text: str) -> list[str]:
    """Extract concise, readable error lines from LaTeX compiler stdout/stderr."""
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


def _run_texlive_fallback(
    tmp_path: Path,
    tex_file: Path,
    pdf_file: Path,
    tex_source: str,
    timeout_seconds: int,
) -> Optional[tuple[bool, Optional[bytes], str, list[str]]]:
    """Attempt compilation with pdflatex/xelatex when Tectonic crashes or is missing."""
    texlive_bin = resolve_texlive_binary(tex_source)
    if texlive_bin is None:
        return None

    try:
        proc = subprocess.run(
            [
                texlive_bin,
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-output-directory",
                str(tmp_path),
                str(tex_file),
            ],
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
        partial_log = "\n".join(
            part for part in (exc.stdout or "", exc.stderr or "") if part
        ).strip()
        timeout_msg = f"TeX Live compilation timed out after {timeout_seconds}s."
        return False, None, f"{partial_log}\n{timeout_msg}".strip(), [timeout_msg]

    combined_log = "\n".join(
        part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()
    )
    errors = extract_error_lines(combined_log)
    if proc.returncode == 0 and pdf_file.is_file():
        return True, pdf_file.read_bytes(), combined_log or "Compiled successfully.", []

    if not errors:
        errors = [
            f"{Path(texlive_bin).name} exited with status {proc.returncode}."
            + (" No PDF was produced." if not pdf_file.is_file() else "")
        ]
    return False, None, combined_log or errors[0], errors


def _should_fallback_to_texlive(returncode: int, log_text: str) -> bool:
    """Fall back when Tectonic aborts/segfaults or lacks a package TeX Live provides."""
    if returncode < 0 or returncode >= 128:
        return True
    lower = log_text.lower()
    return "cannot be found" in lower or ".sty` not found" in lower or "not found" in lower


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

    with tempfile.TemporaryDirectory(prefix="latex_tailor_") as tmpdir:
        tmp_path = Path(tmpdir)
        tex_file = tmp_path / "resume.tex"
        pdf_file = tmp_path / "resume.pdf"
        tex_file.write_text(tex_source, encoding="utf-8")

        if binary is None:
            fallback = _run_texlive_fallback(
                tmp_path, tex_file, pdf_file, tex_source, timeout_seconds
            )
            elapsed = int((time.perf_counter() - start) * 1000)
            if fallback is not None:
                ok, pdf_bytes, log, errors = fallback
                return CompileResult(
                    success=ok,
                    pdf_bytes=pdf_bytes,
                    log=log,
                    errors=errors,
                    duration_ms=elapsed,
                )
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

        combined_log = "\n".join(
            part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()
        )
        errors = extract_error_lines(combined_log)

        if proc.returncode == 0 and pdf_file.is_file():
            elapsed = int((time.perf_counter() - start) * 1000)
            return CompileResult(
                success=True,
                pdf_bytes=pdf_file.read_bytes(),
                log=combined_log or "Compiled successfully with Tectonic.",
                errors=[],
                duration_ms=elapsed,
            )

        if _should_fallback_to_texlive(proc.returncode, combined_log):
            fallback = _run_texlive_fallback(
                tmp_path, tex_file, pdf_file, tex_source, timeout_seconds
            )
            if fallback is not None:
                ok, pdf_bytes, fb_log, fb_errors = fallback
                elapsed = int((time.perf_counter() - start) * 1000)
                if ok:
                    return CompileResult(
                        success=True,
                        pdf_bytes=pdf_bytes,
                        log=f"[Fallback to TeX Live after Tectonic exit {proc.returncode}]\n{fb_log}",
                        errors=[],
                        duration_ms=elapsed,
                    )
                return CompileResult(
                    success=False,
                    pdf_bytes=None,
                    log=f"{combined_log}\n\n[TeX Live fallback output]\n{fb_log}".strip(),
                    errors=fb_errors,
                    duration_ms=elapsed,
                )

        elapsed = int((time.perf_counter() - start) * 1000)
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
