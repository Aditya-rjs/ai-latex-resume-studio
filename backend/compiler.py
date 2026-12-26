"""Local LaTeX-to-PDF compiler using Tectonic with TeX Live fallback (zero AI calls)."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from pypdf import PdfReader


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


def _should_prefer_texlive_directly(tex_source: str) -> bool:
    """Bypass Tectonic when packages known to crash Tectonic (e.g. fontawesome5) are used."""
    return (
        "\\usepackage{fontawesome5}" in tex_source
        or "\\usepackage{fontawesome}" in tex_source
    ) and resolve_texlive_binary(tex_source) is not None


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
    prefer_texlive = _should_prefer_texlive_directly(tex_source)

    with tempfile.TemporaryDirectory(prefix="latex_tailor_") as tmpdir:
        tmp_path = Path(tmpdir)
        tex_file = tmp_path / "resume.tex"
        pdf_file = tmp_path / "resume.pdf"
        tex_file.write_text(tex_source, encoding="utf-8")

        if binary is None or prefer_texlive:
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


def count_pdf_pages(pdf_bytes: Optional[bytes]) -> int:
    """Count pages in compiled PDF bytes using pypdf."""
    if not pdf_bytes:
        return 0
    try:
        return len(PdfReader(io.BytesIO(pdf_bytes)).pages)
    except Exception:
        return 0


_AUTO_FIT_BLOCK_RE = re.compile(
    r"% Auto-fit start[\s\S]*?% Auto-fit end\n?",
    re.MULTILINE,
)


def _strip_auto_fit_block(tex_source: str) -> str:
    """Remove any previously injected auto-fit spacing block before re-fitting."""
    cleaned = _AUTO_FIT_BLOCK_RE.sub("", tex_source)
    # Also clean legacy v1 auto-fit blocks if present in an older working_tex
    cleaned = re.sub(
        r"% Auto-fit level \d+ \(zero content loss\)\n(?:\\(?:setlength|linespread|setlist)[^\n]*\n)+",
        "",
        cleaned,
    )
    return cleaned


def _inject_before_begin_document(tex_source: str, lines: list[str]) -> str:
    block = "\n".join(["% Auto-fit start", *lines, "% Auto-fit end"])
    marker = "\\begin{document}"
    idx = tex_source.find(marker)
    if idx == -1:
        return f"{block}\n{tex_source}"
    return f"{tex_source[:idx]}{block}\n{tex_source[idx:]}"


def _adjust_geometry(tex_source: str, target_scale: float, target_margin: str) -> str:
    updated = re.sub(
        r"(\\usepackage\[[^\]]*\bscale=)([0-9.]+)([^\]]*\]\{geometry\})",
        lambda m: f"{m.group(1)}{max(float(m.group(2)), target_scale):.3f}".rstrip("0").rstrip(".") + m.group(3),
        tex_source,
    )
    updated = re.sub(
        r"(\\usepackage\[[^\]]*\bmargin=)([0-9.]+in)([^\]]*\]\{geometry\})",
        rf"\g<1>{target_margin}\g<3>",
        updated,
    )
    return updated


def _build_one_page_variants(tex_source: str) -> list[str]:
    """Generate progressive, balanced variants to fit 1 page without bottom whitespace."""
    clean_tex = _strip_auto_fit_block(tex_source)
    has_enumitem = "\\usepackage" in clean_tex and "enumitem" in clean_tex

    # Level 1: Expand geometry slightly + \raggedbottom (keeps exact 11pt font & spacing).
    v1 = _adjust_geometry(clean_tex, 0.935, "0.45in")
    v1 = _inject_before_begin_document(v1, ["\\raggedbottom"])

    # Level 2: Slightly wider geometry + gentle 11pt leading trim (avoids dropping to 10pt).
    v2 = _adjust_geometry(clean_tex, 0.95, "0.42in")
    v2 = _inject_before_begin_document(
        v2,
        [
            "\\raggedbottom",
            "\\setlength{\\parskip}{2.5pt}",
            "\\linespread{0.965}\\selectfont",
        ],
    )

    # Level 3: Uniform 10pt with generous line spread so content fills down to the bottom margin.
    base_10pt = re.sub(
        r"(\\documentclass\[[^\]]*\b)11pt([^\]]*\]\{)",
        r"\g<1>10pt\g<2>",
        clean_tex,
        count=1,
    )
    v3 = _adjust_geometry(base_10pt, 0.91, "0.48in")
    v3 = _inject_before_begin_document(
        v3,
        [
            "\\raggedbottom",
            "\\linespread{1.07}\\selectfont",
        ],
    )

    # Level 4: Uniform 10pt with natural leading + wider geometry for denser resumes.
    v4 = _adjust_geometry(base_10pt, 0.94, "0.42in")
    v4 = _inject_before_begin_document(v4, ["\\raggedbottom"])

    # Level 5: Compact fallback for very dense resumes.
    enum_l5 = (
        "\\setlist[itemize]{itemsep=1.5pt,topsep=2pt,parsep=0pt,partopsep=0pt}"
        if has_enumitem
        else ""
    )
    l5_lines = [
        "\\raggedbottom",
        "\\setlength{\\parskip}{2.5pt}",
        "\\setlength{\\itemsep}{1.5pt}",
        "\\setlength{\\topsep}{2pt}",
        "\\setlength{\\partopsep}{0pt}",
        "\\linespread{0.97}\\selectfont",
    ]
    if enum_l5:
        l5_lines.append(enum_l5)
    v5 = _adjust_geometry(base_10pt, 0.955, "0.38in")
    v5 = _inject_before_begin_document(v5, l5_lines)

    return [v1, v2, v3, v4, v5]


@dataclass(frozen=True)
class FitOnePageResult:
    """Result from zero-AI deterministic 1-page layout fitting."""

    working_tex: str
    compile_result: CompileResult
    page_count: int
    adjusted: bool


def fit_latex_to_one_page(
    tex_source: str,
    tectonic_path: str = "tectonic",
    timeout_seconds: int = 45,
) -> FitOnePageResult:
    """Adjust layout proportionally until the compiled PDF fits cleanly on 1 page."""
    clean_tex = _strip_auto_fit_block(tex_source)
    baseline = compile_latex_to_pdf(
        clean_tex, tectonic_path=tectonic_path, timeout_seconds=timeout_seconds
    )
    base_pages = count_pdf_pages(baseline.pdf_bytes)
    if not baseline.success or base_pages <= 1:
        return FitOnePageResult(
            working_tex=clean_tex,
            compile_result=baseline,
            page_count=base_pages,
            adjusted=clean_tex != tex_source,
        )

    best_tex = clean_tex
    best_compile = baseline
    best_pages = base_pages

    for candidate in _build_one_page_variants(clean_tex):
        compiled = compile_latex_to_pdf(
            candidate, tectonic_path=tectonic_path, timeout_seconds=timeout_seconds
        )
        if not compiled.success:
            continue
        pages = count_pdf_pages(compiled.pdf_bytes)
        if pages > 0 and pages <= best_pages:
            best_tex = candidate
            best_compile = compiled
            best_pages = pages
        if pages == 1:
            break

    return FitOnePageResult(
        working_tex=best_tex,
        compile_result=best_compile,
        page_count=best_pages,
        adjusted=best_tex != tex_source,
    )
