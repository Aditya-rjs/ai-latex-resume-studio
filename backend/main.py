"""FastAPI application entrypoint for LaTeX Resume Tailor."""

from __future__ import annotations

import base64
import json
import queue
import threading
import time
from typing import Any, Iterator, Optional

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .compiler import (
    compile_latex_to_pdf,
    count_pdf_pages,
    fit_latex_to_one_page,
    resolve_tectonic_binary,
)
from .config import SUPPORTED_MODELS, Settings, get_settings
from .jd_parser import JDParseError, parse_and_compact_jd
from .storage import Storage
from .tailor_service import TailorServiceError, tailor_resume, tailor_resume_stream


class BaseTexUpdateRequest(BaseModel):
    """Payload for explicitly updating locked base_tex."""

    base_tex: str = Field(..., min_length=1, description="Base Overleaf LaTeX source.")


class WorkingTexUpdateRequest(BaseModel):
    """Payload for saving the editable working_tex buffer."""

    working_tex: str = Field(..., description="Editable working LaTeX buffer.")


class RecompileRequest(BaseModel):
    """Payload for local Tectonic PDF compilation (zero AI calls)."""

    working_tex: str = Field(..., min_length=1, description="LaTeX buffer to compile.")


def _iter_tailor_sse_events(
    *,
    base_tex: str,
    jd_text: Optional[str],
    file_bytes: Optional[bytes],
    filename: Optional[str],
    model_id: str,
    storage: Storage,
    settings: Settings,
    keepalive_interval_s: float = 5.0,
    max_wait_s: float = 65.0,
) -> Iterator[bytes]:
    """Yield SSE-formatted byte chunks for /api/tailor-stream with bounded keepalives."""

    def emit(payload: dict[str, Any]) -> bytes:
        return f"data: {json.dumps(payload)}\n\n".encode("utf-8")

    event_queue: queue.Queue[Optional[bytes]] = queue.Queue()
    client_disconnected = threading.Event()

    def _produce() -> None:
        try:
            event_queue.put(emit({"type": "stage", "stage": "compacting"}))
            compacted = parse_and_compact_jd(
                jd_text=jd_text,
                file_bytes=file_bytes,
                filename=filename,
                max_chars=settings.jd_max_compacted_chars,
                storage=storage,
                api_key=settings.gemini_api_key,
            )
            if client_disconnected.is_set():
                return
            event_queue.put(emit({"type": "stage", "stage": "ai"}))

            for event in tailor_resume_stream(
                base_tex=base_tex,
                compacted_jd=compacted.text,
                model_id=model_id,
                storage=storage,
                settings=settings,
            ):
                if event.event_type == "delta":
                    if not client_disconnected.is_set():
                        event_queue.put(
                            emit({"type": "delta", "partial_tex": event.partial_tex})
                        )
                elif event.event_type == "done" and event.result is not None:
                    res = event.result
                    if not client_disconnected.is_set():
                        event_queue.put(
                            emit(
                                {
                                    "type": "done",
                                    "working_tex": res.working_tex,
                                    "model_id": res.model_id,
                                    "cache_hash": res.cache_hash,
                                    "cached": res.cached,
                                    "usage": {
                                        "input_tokens": res.usage.input_tokens,
                                        "output_tokens": res.usage.output_tokens,
                                        "thought_tokens": res.usage.thought_tokens,
                                        "total_tokens": res.usage.total_tokens,
                                    },
                                    "jd_stats": {
                                        "source_type": compacted.source_type,
                                        "original_chars": compacted.original_chars,
                                        "compacted_chars": compacted.compacted_chars,
                                        "reduction_pct": compacted.reduction_pct,
                                        "image_cache_hit": compacted.image_cache_hit,
                                    },
                                    "compacted_jd": compacted.text,
                                }
                            )
                        )
        except (JDParseError, TailorServiceError) as exc:
            if not client_disconnected.is_set():
                event_queue.put(emit({"type": "error", "detail": str(exc)}))
        except Exception as exc:
            if not client_disconnected.is_set():
                event_queue.put(emit({"type": "error", "detail": f"Tailoring failed: {exc}"}))
        finally:
            event_queue.put(None)

    worker = threading.Thread(
        target=_produce,
        name="tailor-sse-producer",
        daemon=True,
    )
    worker.start()

    deadline = time.monotonic() + max_wait_s
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                yield emit(
                    {
                        "type": "error",
                        "detail": "Gemini streaming call timed out waiting for output.",
                    }
                )
                break
            try:
                chunk = event_queue.get(timeout=min(keepalive_interval_s, remaining))
            except queue.Empty:
                if time.monotonic() >= deadline:
                    yield emit(
                        {
                            "type": "error",
                            "detail": "Gemini streaming call timed out waiting for output.",
                        }
                    )
                    break
                yield b": keepalive\n\n"
                continue
            if chunk is None:
                break
            yield chunk
    finally:
        client_disconnected.set()


def create_app(settings_override: Optional[Settings] = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = settings_override or get_settings()
    storage = Storage(settings.database_path)

    app = FastAPI(
        title="LaTeX Resume Tailor API",
        version="1.0.0",
        description="Token-optimized LaTeX resume tailoring and local Tectonic PDF compilation.",
    )

    allow_origins = list(settings.cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials="*" not in allow_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = settings
    app.state.storage = storage

    @app.get("/")
    def root_status() -> dict[str, str]:
        return {"service": "LaTeX Resume Tailor API", "health": "/api/health"}

    @app.get("/api/health")
    def health_check() -> dict[str, Any]:
        tectonic_bin = resolve_tectonic_binary(settings.tectonic_path)
        return {
            "status": "ok",
            "tectonic_available": tectonic_bin is not None,
            "tectonic_path": tectonic_bin or settings.tectonic_path,
            "gemini_configured": bool(settings.gemini_api_key),
            "default_model": settings.default_model,
            "models": list(SUPPORTED_MODELS),
            "cache_stats": storage.get_cache_stats(),
        }

    @app.get("/api/base-tex")
    def read_base_tex() -> dict[str, Any]:
        record = storage.get_base_tex()
        return {
            "base_tex": record.base_tex,
            "updated_at": record.updated_at,
            "has_base_tex": bool(record.base_tex.strip()),
        }

    @app.put("/api/base-tex")
    def update_base_tex(payload: BaseTexUpdateRequest) -> dict[str, Any]:
        if not payload.base_tex.strip():
            raise HTTPException(status_code=400, detail="Base LaTeX cannot be empty.")
        record = storage.save_base_tex(payload.base_tex)
        return {
            "base_tex": record.base_tex,
            "updated_at": record.updated_at,
            "has_base_tex": True,
        }

    @app.get("/api/working-tex")
    def read_working_tex() -> dict[str, Any]:
        working_tex, updated_at = storage.get_working_tex()
        return {
            "working_tex": working_tex,
            "updated_at": updated_at,
        }

    @app.put("/api/working-tex")
    def update_working_tex(payload: WorkingTexUpdateRequest) -> dict[str, Any]:
        updated_at = storage.save_working_tex(payload.working_tex)
        return {
            "working_tex": payload.working_tex,
            "updated_at": updated_at,
        }

    async def _extract_tailor_inputs(
        request: Request,
    ) -> tuple[str, Optional[str], str, Optional[bytes], Optional[str]]:
        base_record = storage.get_base_tex()
        if not base_record.base_tex.strip():
            raise HTTPException(
                status_code=400,
                detail="Base LaTeX is not set. Click 'Update Base LaTeX' and save your Overleaf source first.",
            )

        content_type = request.headers.get("content-type", "").lower()
        jd_text: Optional[str] = None
        model_id: str = settings.default_model
        file_bytes: Optional[bytes] = None
        filename: Optional[str] = None

        if (
            "multipart/form-data" in content_type
            or "application/x-www-form-urlencoded" in content_type
        ):
            form = await request.form()
            raw_jd = form.get("jd_text")
            if isinstance(raw_jd, str):
                jd_text = raw_jd
            raw_model = form.get("model_id")
            if isinstance(raw_model, str) and raw_model.strip():
                model_id = raw_model.strip()
            upload = form.get("jd_file")
            if isinstance(upload, UploadFile) or (
                upload is not None and hasattr(upload, "read")
            ):
                filename = getattr(upload, "filename", None)
                file_bytes = await upload.read()
        else:
            try:
                body = await request.json()
            except Exception as exc:
                raise HTTPException(
                    status_code=400, detail="Invalid JSON or multipart payload."
                ) from exc
            if not isinstance(body, dict):
                raise HTTPException(status_code=400, detail="JSON body must be an object.")
            jd_text = body.get("jd_text")
            if isinstance(body.get("model_id"), str) and body["model_id"].strip():
                model_id = body["model_id"].strip()

        return base_record.base_tex, jd_text, model_id, file_bytes, filename

    @app.post("/api/tailor")
    async def tailor_endpoint(request: Request) -> dict[str, Any]:
        base_tex, jd_text, model_id, file_bytes, filename = await _extract_tailor_inputs(
            request
        )

        try:
            compacted = parse_and_compact_jd(
                jd_text=jd_text,
                file_bytes=file_bytes,
                filename=filename,
                max_chars=settings.jd_max_compacted_chars,
                storage=storage,
                api_key=settings.gemini_api_key,
            )
            result = tailor_resume(
                base_tex=base_tex,
                compacted_jd=compacted.text,
                model_id=model_id,
                storage=storage,
                settings=settings,
            )
        except JDParseError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except TailorServiceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {
            "working_tex": result.working_tex,
            "model_id": result.model_id,
            "cache_hash": result.cache_hash,
            "cached": result.cached,
            "usage": {
                "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens,
                "thought_tokens": result.usage.thought_tokens,
                "total_tokens": result.usage.total_tokens,
            },
            "jd_stats": {
                "source_type": compacted.source_type,
                "original_chars": compacted.original_chars,
                "compacted_chars": compacted.compacted_chars,
                "reduction_pct": compacted.reduction_pct,
                "image_cache_hit": compacted.image_cache_hit,
            },
            "compacted_jd": compacted.text,
        }

    @app.post("/api/tailor-stream")
    async def tailor_stream_endpoint(request: Request) -> StreamingResponse:
        base_tex, jd_text, model_id, file_bytes, filename = await _extract_tailor_inputs(
            request
        )

        return StreamingResponse(
            _iter_tailor_sse_events(
                base_tex=base_tex,
                jd_text=jd_text,
                file_bytes=file_bytes,
                filename=filename,
                model_id=model_id,
                storage=storage,
                settings=settings,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/recompile")
    def recompile_endpoint(payload: RecompileRequest) -> dict[str, Any]:
        # Save working buffer separately; never modifies base_tex and never calls AI.
        storage.save_working_tex(payload.working_tex)
        compile_result = compile_latex_to_pdf(
            payload.working_tex,
            tectonic_path=settings.tectonic_path,
        )
        pdf_b64 = (
            base64.b64encode(compile_result.pdf_bytes).decode("ascii")
            if compile_result.pdf_bytes is not None
            else None
        )
        return {
            "success": compile_result.success,
            "pdf_base64": pdf_b64,
            "log": compile_result.log,
            "errors": compile_result.errors,
            "duration_ms": compile_result.duration_ms,
            "page_count": count_pdf_pages(compile_result.pdf_bytes),
        }

    @app.post("/api/fit-one-page")
    def fit_one_page_endpoint(payload: RecompileRequest) -> dict[str, Any]:
        # Zero-AI deterministic spacing adjustment so content fits on 1 page without losing keywords.
        fit_result = fit_latex_to_one_page(
            payload.working_tex,
            tectonic_path=settings.tectonic_path,
        )
        storage.save_working_tex(fit_result.working_tex)
        pdf_b64 = (
            base64.b64encode(fit_result.compile_result.pdf_bytes).decode("ascii")
            if fit_result.compile_result.pdf_bytes is not None
            else None
        )
        return {
            "working_tex": fit_result.working_tex,
            "adjusted": fit_result.adjusted,
            "page_count": fit_result.page_count,
            "success": fit_result.compile_result.success,
            "pdf_base64": pdf_b64,
            "log": fit_result.compile_result.log,
            "errors": fit_result.compile_result.errors,
            "duration_ms": fit_result.compile_result.duration_ms,
        }

    return app


app = create_app()
