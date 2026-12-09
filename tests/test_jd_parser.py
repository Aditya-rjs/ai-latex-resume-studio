"""Unit tests for JD multi-format parsing and boilerplate compaction."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from docx import Document

from backend.jd_parser import (
    JDParseError,
    compact_jd_text,
    extract_text_from_docx,
    parse_and_compact_jd,
)
from backend.storage import Storage


def test_compact_jd_strips_boilerplate_and_duplicates() -> None:
    raw_jd = """
    Senior Backend Engineer

    About Us:
    We are a global innovator changing the world since 2010. Visit https://example.com/about

    Responsibilities:
    - Build scalable Python and FastAPI microservices
    - Build scalable Python and FastAPI microservices
    * Optimize PostgreSQL queries and Redis caching

    Requirements:
    - 4+ years of Python, Docker, and Kubernetes experience

    Benefits & Perks:
    - Unlimited PTO, 401(k) matching, medical, dental, and vision insurance.

    Equal Opportunity Employer:
    We are an equal opportunity employer without regard to race, veteran status, or disability.
    """
    compacted, orig_len, comp_len, reduction = compact_jd_text(raw_jd)
    assert orig_len > comp_len
    assert reduction > 30.0
    assert "Python" in compacted
    assert "FastAPI" in compacted
    assert "PostgreSQL" in compacted
    assert "Kubernetes" in compacted
    assert "equal opportunity" not in compacted.lower()
    assert "unlimited pto" not in compacted.lower()
    assert "https://example.com" not in compacted
    assert compacted.count("Build scalable Python and FastAPI microservices") == 1


def test_extract_docx_and_parse_and_compact(tmp_path) -> None:
    doc = Document()
    doc.add_paragraph("Platform Engineer")
    doc.add_paragraph("Required Skills: Terraform, AWS, Python, CI/CD.")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Stack"
    table.rows[0].cells[1].text = "Kubernetes, Go"
    buf = io.BytesIO()
    doc.save(buf)

    extracted = extract_text_from_docx(buf.getvalue())
    assert "Terraform" in extracted
    assert "Stack | Kubernetes, Go" in extracted

    storage = Storage(tmp_path / "db.sqlite")
    result = parse_and_compact_jd(
        file_bytes=buf.getvalue(),
        filename="jd.docx",
        storage=storage,
    )
    assert result.source_type == "docx"
    assert "Terraform" in result.text


def test_image_jd_uses_sha256_cache(tmp_path) -> None:
    storage = Storage(tmp_path / "db.sqlite")
    calls = 0

    class FakeInteractions:
        def create(self, **kwargs):
            nonlocal calls
            calls += 1
            return SimpleNamespace(
                output_text="Staff ML Engineer\n- PyTorch, CUDA, Distributed Training"
            )

    class FakeClient:
        def __init__(self, api_key: str):
            self.interactions = FakeInteractions()

    fake_png = b"\x89PNG\r\n\x1a\nfake-image-payload"
    first = parse_and_compact_jd(
        file_bytes=fake_png,
        filename="jd.png",
        storage=storage,
        api_key="test-key",
        client_factory=FakeClient,
    )
    second = parse_and_compact_jd(
        file_bytes=fake_png,
        filename="jd.png",
        storage=storage,
        api_key="test-key",
        client_factory=FakeClient,
    )

    assert calls == 1
    assert first.image_cache_hit is False
    assert second.image_cache_hit is True
    assert "PyTorch" in second.text


def test_unsupported_extension_raises_error(tmp_path) -> None:
    storage = Storage(tmp_path / "db.sqlite")
    with pytest.raises(JDParseError, match="Unsupported JD file type"):
        parse_and_compact_jd(
            file_bytes=b"hello",
            filename="jd.exe",
            storage=storage,
        )
