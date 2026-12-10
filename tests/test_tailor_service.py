"""Unit tests for Gemini tailoring service and SHA-256 token cache."""

from __future__ import annotations

from types import SimpleNamespace

from backend.config import Settings
from backend.storage import Storage
from backend.tailor_service import (
    clean_latex_response,
    tailor_resume,
    tailor_resume_stream,
)


def _make_settings(tmp_path, api_key: str = "fake-key") -> Settings:
    return Settings(
        gemini_api_key=api_key,
        default_model="gemini-4-hydrogen",
        thinking_level="low",
        max_output_tokens=4096,
        temperature=0.15,
        jd_max_compacted_chars=6000,
        database_path=tmp_path / "tailor.db",
        tectonic_path="tectonic",
        cors_origins=("http://localhost:5173",),
    )


def test_clean_latex_response_strips_markdown_fences() -> None:
    base = "\\documentclass{article}\n\\begin{document}\nHi\n\\end{document}"
    raw = "Here is the code:\n```latex\n\\documentclass{article}\n\\begin{document}\nTailored\n\\end{document}\n```"
    cleaned = clean_latex_response(raw, base)
    assert cleaned.startswith("\\documentclass{article}")
    assert cleaned.endswith("\\end{document}")
    assert "```" not in cleaned


def test_tailor_resume_caches_by_hash_and_saves_tokens(tmp_path) -> None:
    settings = _make_settings(tmp_path)
    storage = Storage(settings.database_path)
    base_tex = "\\documentclass{article}\n\\begin{document}\nPython Dev\n\\end{document}"
    storage.save_base_tex(base_tex)

    api_calls = 0
    captured_configs: list[dict] = []

    class FakeInteractions:
        def create(self, **kwargs):
            nonlocal api_calls
            api_calls += 1
            captured_configs.append(kwargs)
            return SimpleNamespace(
                output_text="```latex\n\\documentclass{article}\n\\begin{document}\nFastAPI Python Dev\n\\end{document}\n```",
                usage=SimpleNamespace(
                    total_input_tokens=120,
                    total_output_tokens=80,
                    total_thought_tokens=15,
                    total_tokens=215,
                ),
            )

    class FakeClient:
        def __init__(self, api_key: str):
            self.interactions = FakeInteractions()

    first = tailor_resume(
        base_tex=base_tex,
        compacted_jd="Need FastAPI and Python",
        model_id="gemini-4-hydrogen",
        storage=storage,
        settings=settings,
        client_factory=FakeClient,
    )
    second = tailor_resume(
        base_tex=base_tex,
        compacted_jd="Need FastAPI and Python",
        model_id="gemini-4-hydrogen",
        storage=storage,
        settings=settings,
        client_factory=FakeClient,
    )

    assert api_calls == 1
    assert first.cached is False
    assert first.usage.total_tokens == 215
    assert "FastAPI Python Dev" in first.working_tex
    assert captured_configs[0]["store"] is False
    assert captured_configs[0]["timeout"] == 45.0
    assert captured_configs[0]["generation_config"]["thinking_level"] == "low"
    assert "temperature" not in captured_configs[0]["generation_config"]

    assert second.cached is True
    assert second.usage.total_tokens == 0
    assert second.working_tex == first.working_tex
    # Locked base_tex remains untouched
    assert storage.get_base_tex().base_tex == base_tex


def test_tailor_resume_stream_preserves_preamble_and_streams_deltas(tmp_path) -> None:
    settings = _make_settings(tmp_path)
    storage = Storage(settings.database_path)
    base_tex = (
        "\\documentclass{article}\n\\usepackage{fontawesome5}\n"
        "\\begin{document}\nPython Dev\n\\end{document}"
    )

    class FakeInteractions:
        def create(self, **kwargs):
            assert kwargs["stream"] is True
            # Immutable preamble should NOT be sent to AI
            assert "\\usepackage{fontawesome5}" not in kwargs["input"]
            return iter(
                [
                    SimpleNamespace(
                        event_type="step.delta",
                        delta=SimpleNamespace(type="text", text="\\begin{document}\n"),
                    ),
                    SimpleNamespace(
                        event_type="step.delta",
                        delta=SimpleNamespace(type="text", text="FastAPI Dev\n\\end{document}"),
                    ),
                    SimpleNamespace(
                        event_type="interaction.completed",
                        interaction=SimpleNamespace(
                            usage=SimpleNamespace(
                                total_input_tokens=80,
                                total_output_tokens=30,
                                total_thought_tokens=5,
                                total_tokens=115,
                            )
                        ),
                    ),
                ]
            )

    class FakeClient:
        def __init__(self, api_key: str):
            self.interactions = FakeInteractions()

    events = list(
        tailor_resume_stream(
            base_tex=base_tex,
            compacted_jd="Need FastAPI",
            model_id="gemini-4-hydrogen",
            storage=storage,
            settings=settings,
            client_factory=FakeClient,
        )
    )
    assert [e.event_type for e in events] == ["delta", "delta", "done"]
    final = events[-1].result
    assert final is not None
    assert "\\usepackage{fontawesome5}" in final.working_tex
    assert "FastAPI Dev" in final.working_tex
    assert final.usage.total_tokens == 115
