"""API integration tests covering base_tex lock, tailor caching, and recompile isolation."""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.compiler import CompileResult
from backend.config import Settings
from backend.main import (
    BaseTexUpdateRequest,
    RecompileRequest,
    WorkingTexUpdateRequest,
    create_app,
)


def _test_settings(tmp_path) -> Settings:
    return Settings(
        gemini_api_key="test-key",
        default_model="gemini-helium",
        thinking_level="low",
        max_output_tokens=4096,
        temperature=0.15,
        jd_max_compacted_chars=6000,
        database_path=tmp_path / "api_test.db",
        tectonic_path="tectonic",
        cors_origins=("http://localhost:5173",),
    )


def _get_endpoint(app, path: str, method: str):
    for route in app.routes:
        if getattr(route, "path", None) == path and method in getattr(
            route, "methods", set()
        ):
            return route.endpoint
    raise AssertionError(f"Route {method} {path} not found")


def _run_coro_sync(coro):
    """Drive a socket-free coroutine synchronously without creating an asyncio socketpair."""
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


class _FakeRequest:
    def __init__(self, *, json_body=None, form_data=None, content_type="application/json"):
        self.headers = {"content-type": content_type}
        self._json_body = json_body
        self._form_data = form_data

    async def json(self):
        return self._json_body

    async def form(self):
        return self._form_data


def test_openapi_schema_exposes_all_expected_routes(tmp_path) -> None:
    app = create_app(_test_settings(tmp_path))
    schema = app.openapi()
    paths = schema["paths"]
    assert "/api/health" in paths
    assert "/api/base-tex" in paths
    assert "/api/working-tex" in paths
    assert "/api/tailor" in paths
    assert "/api/tailor-stream" in paths
    assert "/api/recompile" in paths
    assert "/api/fit-one-page" in paths
    assert "get" in paths["/api/base-tex"]
    assert "put" in paths["/api/base-tex"]


def test_tailor_stream_returns_sse_headers_and_events(monkeypatch, tmp_path) -> None:
    app = create_app(_test_settings(tmp_path))
    put_base_ep = _get_endpoint(app, "/api/base-tex", "PUT")
    stream_ep = _get_endpoint(app, "/api/tailor-stream", "POST")

    base_tex = "\\documentclass{article}\n\\begin{document}\nBase\n\\end{document}"
    put_base_ep(BaseTexUpdateRequest(base_tex=base_tex))

    class FakeInteractions:
        def create(self, **kwargs):
            assert kwargs["timeout"] == 50.0
            assert kwargs["stream"] is True
            return iter(
                [
                    SimpleNamespace(
                        event_type="step.delta",
                        delta=SimpleNamespace(type="text", text="\\begin{document}\nTailored\n\\end{document}"),
                    ),
                    SimpleNamespace(
                        event_type="interaction.completed",
                        interaction=SimpleNamespace(
                            usage=SimpleNamespace(
                                total_input_tokens=40,
                                total_output_tokens=20,
                                total_thought_tokens=0,
                                total_tokens=60,
                            )
                        ),
                    ),
                ]
            )

    class FakeGenAIClient:
        def __init__(self, api_key: str, **kwargs):
            assert kwargs["http_options"]["retry_options"]["attempts"] == 1
            self.interactions = FakeInteractions()

    monkeypatch.setattr("backend.tailor_service.genai.Client", FakeGenAIClient)

    resp = _run_coro_sync(
        stream_ep(
            _FakeRequest(
                json_body={"jd_text": "Python FastAPI engineer", "model_id": "gemini-4-hydrogen"}
            )
        )
    )
    assert resp.media_type == "text/event-stream"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["connection"] == "keep-alive"
    assert resp.headers["x-accel-buffering"] == "no"

    from backend.main import _iter_tailor_sse_events

    chunks = [
        chunk.decode("utf-8")
        for chunk in _iter_tailor_sse_events(
            base_tex=base_tex,
            jd_text="Python FastAPI engineer",
            file_bytes=None,
            filename=None,
            model_id="gemini-4-hydrogen",
            storage=app.state.storage,
            settings=app.state.settings,
        )
    ]
    joined = "".join(chunks)
    assert "data: " in joined
    assert '"type": "stage"' in joined
    assert '"type": "delta"' in joined
    assert '"type": "done"' in joined


def test_full_workflow_preserves_base_tex_and_separates_recompile(
    monkeypatch, tmp_path
) -> None:
    app = create_app(_test_settings(tmp_path))

    root_ep = _get_endpoint(app, "/", "GET")
    health_ep = _get_endpoint(app, "/api/health", "GET")
    get_base_ep = _get_endpoint(app, "/api/base-tex", "GET")
    put_base_ep = _get_endpoint(app, "/api/base-tex", "PUT")
    get_working_ep = _get_endpoint(app, "/api/working-tex", "GET")
    put_working_ep = _get_endpoint(app, "/api/working-tex", "PUT")
    tailor_ep = _get_endpoint(app, "/api/tailor", "POST")
    recompile_ep = _get_endpoint(app, "/api/recompile", "POST")

    # 1. Root & health check + empty base_tex check
    assert root_ep()["health"] == "/api/health"
    health = health_ep()
    assert health["status"] == "ok"
    assert health["default_model"] == "gemini-helium"
    assert [m["id"] for m in health["models"][:2]] == [
        "gemini-helium",
        "gemini-4-hydrogen",
    ]
    assert get_base_ep()["has_base_tex"] is False
    with pytest.raises(HTTPException) as exc_info:
        _run_coro_sync(
            tailor_ep(_FakeRequest(json_body={"jd_text": "Python FastAPI engineer"}))
        )
    assert exc_info.value.status_code == 400

    # 2. Save locked base_tex
    base_tex = "\\documentclass{article}\n\\begin{document}\nOriginal Base\n\\end{document}"
    saved_base = put_base_ep(BaseTexUpdateRequest(base_tex=base_tex))
    assert saved_base["has_base_tex"] is True

    # 3. Mock Gemini Interactions client inside tailor_service (zero live network calls)
    ai_calls = 0

    class FakeInteractions:
        def create(self, **kwargs):
            nonlocal ai_calls
            ai_calls += 1
            # Verify tailoring ALWAYS receives locked base_tex, never previous tailored text
            assert "Original Base" in kwargs["input"]
            assert "Tailored Pass 1" not in kwargs["input"]
            return SimpleNamespace(
                output_text=(
                    "\\documentclass{article}\n\\begin{document}\n"
                    f"Tailored Pass {ai_calls}\n\\end{{document}}"
                ),
                usage=SimpleNamespace(
                    total_input_tokens=100,
                    total_output_tokens=50,
                    total_thought_tokens=10,
                    total_tokens=160,
                ),
            )

    class FakeGenAIClient:
        def __init__(self, api_key: str, **kwargs):
            assert kwargs["http_options"]["retry_options"]["attempts"] == 1
            self.interactions = FakeInteractions()

    monkeypatch.setattr("backend.tailor_service.genai.Client", FakeGenAIClient)

    # First tailor call via multipart/form-data simulation -> hits mocked AI
    data1 = _run_coro_sync(
        tailor_ep(
            _FakeRequest(
                content_type="multipart/form-data",
                form_data={
                    "jd_text": "Python FastAPI role\nEqual Opportunity Employer.",
                    "model_id": "gemini-4-hydrogen",
                },
            )
        )
    )
    assert data1["cached"] is False
    assert data1["usage"]["total_tokens"] == 160
    assert "Tailored Pass 1" in data1["working_tex"]

    # Second identical tailor call -> SHA-256 cache hit, 0 tokens
    data2 = _run_coro_sync(
        tailor_ep(
            _FakeRequest(
                content_type="multipart/form-data",
                form_data={
                    "jd_text": "Python FastAPI role\nEqual Opportunity Employer.",
                    "model_id": "gemini-4-hydrogen",
                },
            )
        )
    )
    assert data2["cached"] is True
    assert data2["usage"]["total_tokens"] == 0
    assert ai_calls == 1

    # New JD + different model -> reads from locked base_tex, not Tailored Pass 1
    data3 = _run_coro_sync(
        tailor_ep(
            _FakeRequest(
                json_body={
                    "jd_text": "Kubernetes Platform Engineer",
                    "model_id": "gemini-3.8-flash",
                }
            )
        )
    )
    assert data3["model_id"] == "gemini-3.8-flash"
    assert ai_calls == 2

    # 4. Working buffer updates and Recompile never call AI and never touch base_tex
    put_working_ep(WorkingTexUpdateRequest(working_tex="\\documentclass{article}\\begin{document}Edit\\end{document}"))
    assert "Edit" in get_working_ep()["working_tex"]

    def fake_compile(tex_source: str, tectonic_path: str = "tectonic"):
        return CompileResult(
            success=True,
            pdf_bytes=b"%PDF-1.4\n%ok\n",
            log="Compiled ok",
            errors=[],
            duration_ms=42,
        )

    monkeypatch.setattr("backend.main.compile_latex_to_pdf", fake_compile)
    rec_data = recompile_ep(
        RecompileRequest(
            working_tex="\\documentclass{article}\\begin{document}Manual Edit\\end{document}"
        )
    )
    assert rec_data["success"] is True
    assert base64.b64decode(rec_data["pdf_base64"]).startswith(b"%PDF-1.4")
    assert ai_calls == 2  # Recompile never calls AI.
    assert get_base_ep()["base_tex"] == base_tex


def test_tailor_stream_emits_keepalive_during_slow_ai_response(
    monkeypatch, tmp_path
) -> None:
    import time
    from backend.main import _iter_tailor_sse_events

    app = create_app(_test_settings(tmp_path))
    base_tex = "\\documentclass{article}\n\\begin{document}\nBase\n\\end{document}"

    def slow_stream():
        time.sleep(0.15)
        yield SimpleNamespace(
            event_type="step.delta",
            delta=SimpleNamespace(type="text", text="\\begin{document}\nTailored\n\\end{document}"),
        )
        yield SimpleNamespace(
            event_type="interaction.completed",
            interaction=SimpleNamespace(
                usage=SimpleNamespace(
                    total_input_tokens=10,
                    total_output_tokens=10,
                    total_thought_tokens=0,
                    total_tokens=20,
                )
            ),
        )

    class FakeInteractions:
        def create(self, **kwargs):
            return slow_stream()

    class FakeGenAIClient:
        def __init__(self, api_key: str, **kwargs):
            assert kwargs["http_options"]["retry_options"]["attempts"] == 1
            self.interactions = FakeInteractions()

    monkeypatch.setattr("backend.tailor_service.genai.Client", FakeGenAIClient)

    chunks = [
        chunk.decode("utf-8")
        for chunk in _iter_tailor_sse_events(
            base_tex=base_tex,
            jd_text="Python FastAPI engineer",
            file_bytes=None,
            filename=None,
            model_id="gemini-4-hydrogen",
            storage=app.state.storage,
            settings=app.state.settings,
            keepalive_interval_s=0.03,
        )
    ]
    assert ": keepalive\n\n" in chunks
    joined = "".join(chunks)
    assert '"type": "stage"' in joined
    assert '"type": "delta"' in joined
    assert '"type": "done"' in joined


def test_tailor_stream_enforces_max_wait_deadline(monkeypatch, tmp_path) -> None:
    import threading
    from backend.main import _iter_tailor_sse_events

    app = create_app(_test_settings(tmp_path))
    base_tex = "\\documentclass{article}\n\\begin{document}\nBase\n\\end{document}"
    release = threading.Event()

    def stalled_stream():
        release.wait(timeout=2.0)
        yield SimpleNamespace(
            event_type="step.delta",
            delta=SimpleNamespace(type="text", text="\\begin{document}\nLate\n\\end{document}"),
        )

    class FakeInteractions:
        def create(self, **kwargs):
            return stalled_stream()

    class FakeGenAIClient:
        def __init__(self, api_key: str, **kwargs):
            assert kwargs["http_options"]["retry_options"]["attempts"] == 1
            self.interactions = FakeInteractions()

    monkeypatch.setattr("backend.tailor_service.genai.Client", FakeGenAIClient)

    try:
        chunks = [
            chunk.decode("utf-8")
            for chunk in _iter_tailor_sse_events(
                base_tex=base_tex,
                jd_text="Python FastAPI engineer",
                file_bytes=None,
                filename=None,
                model_id="gemini-4-hydrogen",
                storage=app.state.storage,
                settings=app.state.settings,
                keepalive_interval_s=0.02,
                max_wait_s=0.08,
            )
        ]
    finally:
        release.set()

    joined = "".join(chunks)
    assert '"type": "error"' in joined
    assert "timed out" in joined
