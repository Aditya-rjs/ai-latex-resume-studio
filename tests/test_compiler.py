"""Unit tests for isolated local Tectonic compiler wrapper."""

from __future__ import annotations

import subprocess

from backend.compiler import (
    compile_latex_to_pdf,
    extract_error_lines,
    fit_latex_to_one_page,
)


def test_extract_error_lines_parses_latex_errors() -> None:
    log = (
        "note: running xetex\n"
        "! Undefined control sequence.\n"
        "l.12 \\badcommand\n"
        "error: halted on error\n"
    )
    errors = extract_error_lines(log)
    assert "! Undefined control sequence." in errors
    assert "error: halted on error" in errors


def test_compile_missing_binary_returns_clean_error(monkeypatch) -> None:
    monkeypatch.setattr("backend.compiler.resolve_texlive_binary", lambda _: None)
    res = compile_latex_to_pdf(
        "\\documentclass{article}\\begin{document}Hi\\end{document}",
        tectonic_path="nonexistent_tectonic_binary_xyz",
    )
    assert res.success is False
    assert res.pdf_bytes is None
    assert "not found" in res.errors[0].lower()


def test_compile_falls_back_to_pdflatex_when_tectonic_crashes(
    monkeypatch, tmp_path
) -> None:
    fake_bin = tmp_path / "tectonic.exe"
    fake_bin.write_text("", encoding="utf-8")
    monkeypatch.setattr("backend.compiler.resolve_texlive_binary", lambda _: "pdflatex")

    def fake_run(cmd, **kwargs):
        if str(cmd[0]).endswith("tectonic.exe"):
            return subprocess.CompletedProcess(
                args=cmd, returncode=-11, stdout="note: Running TeX ...", stderr=""
            )
        outdir = cmd[cmd.index("-output-directory") + 1]
        with open(f"{outdir}/resume.pdf", "wb") as handle:
            handle.write(b"%PDF-1.4\n%texlive-fallback\n")
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="Output written on resume.pdf", stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    res = compile_latex_to_pdf(
        "\\documentclass{article}\\usepackage{fontawesome5}\\begin{document}\\faGithub\\end{document}",
        tectonic_path=str(fake_bin),
        timeout_seconds=10,
    )
    assert res.success is True
    assert res.pdf_bytes is not None
    assert b"%texlive-fallback" in res.pdf_bytes
    assert res.errors == []


def test_fit_latex_to_one_page_tightens_spacing_until_single_page(monkeypatch) -> None:
    from backend.compiler import CompileResult

    calls = 0

    def fake_compile(tex_source: str, tectonic_path: str = "tectonic", timeout_seconds: int = 45):
        nonlocal calls
        calls += 1
        return CompileResult(
            success=True,
            pdf_bytes=b"%PDF-1.4\n%mock",
            log="ok",
            errors=[],
            duration_ms=10,
        )

    def fake_count(pdf_bytes):
        # First call (baseline) is 2 pages; first spacing variant reduces to 1 page
        return 2 if calls == 1 else 1

    monkeypatch.setattr("backend.compiler.compile_latex_to_pdf", fake_compile)
    monkeypatch.setattr("backend.compiler.count_pdf_pages", fake_count)

    tex = (
        "\\documentclass[a4paper,11pt]{article}\n"
        "\\usepackage[scale=0.9]{geometry}\n"
        "\\begin{document}\nHello\n\\end{document}"
    )
    fit = fit_latex_to_one_page(tex)
    assert fit.adjusted is True
    assert fit.page_count == 1
    assert "scale=0.935" in fit.working_tex
    assert "\\raggedbottom" in fit.working_tex


def test_fit_latex_to_one_page_uses_balanced_intermediate_level_before_10pt(
    monkeypatch,
) -> None:
    from backend.compiler import CompileResult

    calls = 0

    def fake_compile(tex_source: str, tectonic_path: str = "tectonic", timeout_seconds: int = 45):
        nonlocal calls
        calls += 1
        return CompileResult(
            success=True,
            pdf_bytes=b"%PDF-1.4\n%mock",
            log="ok",
            errors=[],
            duration_ms=10,
        )

    def fake_count(pdf_bytes):
        # Baseline and Level 1 stay 2p; Level 2 (11pt + 0.95 + 0.965 spread) fits on 1p
        return 2 if calls <= 2 else 1

    monkeypatch.setattr("backend.compiler.compile_latex_to_pdf", fake_compile)
    monkeypatch.setattr("backend.compiler.count_pdf_pages", fake_count)

    tex = (
        "\\documentclass[a4paper,11pt]{article}\n"
        "\\usepackage[scale=0.9]{geometry}\n"
        "\\begin{document}\nHello\n\\end{document}"
    )
    fit = fit_latex_to_one_page(tex)
    assert fit.adjusted is True
    assert fit.page_count == 1
    assert "11pt" in fit.working_tex
    assert "scale=0.95" in fit.working_tex
    assert "\\linespread{0.965}" in fit.working_tex


def test_compile_success_with_mocked_tectonic(monkeypatch, tmp_path) -> None:
    fake_bin = tmp_path / "tectonic.exe"
    fake_bin.write_text("", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        assert kwargs.get("stdin") == subprocess.DEVNULL
        assert kwargs.get("timeout") == 10
        outdir = cmd[cmd.index("--outdir") + 1]
        with open(f"{outdir}/resume.pdf", "wb") as handle:
            handle.write(b"%PDF-1.4\n%fake-pdf\n")
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="Built resume.pdf", stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    res = compile_latex_to_pdf(
        "\\documentclass{article}\\begin{document}Hi\\end{document}",
        tectonic_path=str(fake_bin),
        timeout_seconds=10,
    )
    assert res.success is True
    assert res.pdf_bytes is not None
    assert res.pdf_bytes.startswith(b"%PDF-1.4")
    assert res.errors == []
