"""Unit tests for SQLite persistence and SHA-256 caching."""

from __future__ import annotations

from backend.storage import Storage, compute_tailor_hash


def test_base_tex_and_working_tex_are_strictly_isolated(tmp_path) -> None:
    storage = Storage(tmp_path / "state.db")

    assert storage.get_base_tex().base_tex == ""

    storage.save_base_tex("\\documentclass{article}\\begin{document}Base\\end{document}")
    storage.save_working_tex(
        "\\documentclass{article}\\begin{document}Tailored\\end{document}"
    )

    assert "Base" in storage.get_base_tex().base_tex
    assert "Tailored" in storage.get_working_tex()[0]


def test_tailor_cache_hit_increments_counter(tmp_path) -> None:
    storage = Storage(tmp_path / "state.db")
    key = compute_tailor_hash("base", "jd", "gemini-4-hydrogen")
    storage.save_cached_tailor(key, "gemini-4-hydrogen", "base", "jd", "tailored")

    hit1 = storage.get_cached_tailor(key)
    hit2 = storage.get_cached_tailor(key)

    assert hit1 is not None
    assert hit1.working_tex == "tailored"
    assert hit1.hit_count == 1
    assert hit2 is not None
    assert hit2.hit_count == 2
    assert storage.get_cache_stats() == {"cached_entries": 1, "total_cache_hits": 2}
