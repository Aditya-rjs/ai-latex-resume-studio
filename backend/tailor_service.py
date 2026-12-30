"""Gemini-powered LaTeX resume tailoring service with strict token optimization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterator, Optional

from google import genai

from .config import ALLOWED_MODEL_IDS, Settings
from .storage import Storage, compute_tailor_hash

SYSTEM_INSTRUCTION = (
    "You are an expert ATS resume optimizer and LaTeX editor. "
    "Return ONLY the tailored LaTeX document body (from \\begin{document} through "
    "\\end{document} when provided), with zero markdown fences and zero commentary.\n"
    "Rules:\n"
    "1. Preserve the exact section structure, custom macros/environments, dates, "
    "employers, job titles, degrees, and contact info from BASE_BODY.\n"
    "2. Tailor summary, skills, and existing bullet points to naturally integrate "
    "relevant keywords, tools, and domain terms from COMPACTED_JD for >95 ATS match.\n"
    "3. Use crisp human phrasing (Action + Method/Tool + Impact). Never fabricate "
    "credentials, employers, or unsupported metrics, and avoid cliché buzzwords.\n"
    "4. Escape LaTeX specials (\\%, \\&, \\_, \\$, \\#) and keep all braces and "
    "environments strictly balanced.\n"
    "5. Strict 1-Page Fit: Keep every rewritten bullet no longer than its "
    "original character count in BASE_BODY (at most the same number of lines, avoiding "
    "1-3 word orphan wraps) so the tailored resume naturally fits cleanly on 1 full "
    "page without overflowing or leaving empty whitespace."
)

_FENCE_START_RE = re.compile(r"^\s*```(?:latex|tex)?\s*\n?", re.IGNORECASE)
_FENCE_END_RE = re.compile(r"\n?\s*```\s*$")


class TailorServiceError(RuntimeError):
    """Raised when AI tailoring fails or configuration is invalid."""


@dataclass(frozen=True)
class TokenUsage:
    """Token accounting returned for each tailoring request."""

    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class TailorResult:
    """Output from a resume tailoring request."""

    working_tex: str
    model_id: str
    cache_hash: str
    cached: bool
    usage: TokenUsage


@dataclass(frozen=True)
class TailorStreamEvent:
    """Incremental event yielded during streaming resume tailoring."""

    event_type: str  # "delta" | "done"
    partial_tex: str = ""
    result: Optional[TailorResult] = None


def _supports_sampling_temperature(model_id: str) -> bool:
    """Gemini Helium, 4, and 3.6+ deprecate temperature/top_p/top_k in favor of thinking_level."""
    modern_prefixes = (
        "gemini-helium",
        "gemini-4-",
        "gemini-3.6-",
        "gemini-3.7-",
        "gemini-3.8-",
    )
    return not model_id.startswith(modern_prefixes)


def split_latex_preamble(base_tex: str) -> tuple[str, str]:
    """Split LaTeX at \\begin{document} so immutable preambles cost zero AI tokens."""
    marker = "\\begin{document}"
    idx = base_tex.find(marker)
    if idx == -1:
        return "", base_tex
    return base_tex[:idx], base_tex[idx:]


def merge_latex_body(preamble: str, raw_body: str, base_tex: str) -> str:
    """Clean model output and reattach the preserved preamble safely."""
    text = raw_body.strip()
    text = _FENCE_START_RE.sub("", text)
    text = _FENCE_END_RE.sub("", text).strip()

    # If the model echoed \documentclass anyway, strip up to \begin{document} when we have preamble
    if preamble and "\\begin{document}" in text:
        body_start = text.find("\\begin{document}")
        text = text[body_start:]
    elif not preamble and "\\documentclass" in base_tex and "\\documentclass" in text:
        doc_start = text.find("\\documentclass")
        if doc_start > 0:
            text = text[doc_start:]

    if "\\end{document}" in base_tex and "\\end{document}" in text:
        doc_end = text.rfind("\\end{document}")
        text = text[: doc_end + len("\\end{document}")]

    text = text.strip()
    if not text:
        raise TailorServiceError("Model returned an empty LaTeX response.")

    if preamble:
        if "\\begin{document}" not in text:
            raise TailorServiceError(
                "Model response omitted \\begin{document}; rejected to protect resume structure."
            )
        combined = f"{preamble}{text}"
    else:
        combined = text

    if "\\documentclass" in base_tex and "\\documentclass" not in combined:
        raise TailorServiceError(
            "Model response omitted \\documentclass; rejected to protect resume structure."
        )
    if "\\end{document}" in base_tex and "\\end{document}" not in combined:
        raise TailorServiceError(
            "Model response omitted \\end{document}; rejected incomplete LaTeX output."
        )
    return combined


def clean_latex_response(raw_output: str, base_tex: str) -> str:
    """Strip accidental markdown wrappers and validate LaTeX boundaries."""
    return merge_latex_body("", raw_output, base_tex)


def _extract_usage(interaction: object) -> TokenUsage:
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return TokenUsage()
    return TokenUsage(
        input_tokens=int(getattr(usage, "total_input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "total_output_tokens", 0) or 0),
        thought_tokens=int(getattr(usage, "total_thought_tokens", 0) or 0),
        total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
    )


def _prepare_tailor_inputs(
    *,
    base_tex: str,
    compacted_jd: str,
    model_id: str,
    storage: Storage,
    settings: Settings,
) -> tuple[str, str, Optional[TailorResult]]:
    if not base_tex.strip():
        raise TailorServiceError(
            "Base LaTeX is empty. Save your Base LaTeX before tailoring."
        )
    if not compacted_jd.strip():
        raise TailorServiceError("Compacted job description is empty.")

    selected_model = model_id.strip() or settings.default_model
    if selected_model not in ALLOWED_MODEL_IDS:
        allowed = ", ".join(ALLOWED_MODEL_IDS)
        raise TailorServiceError(
            f"Unsupported model '{selected_model}'. Choose one of: {allowed}."
        )

    cache_hash = compute_tailor_hash(base_tex, compacted_jd, selected_model)
    cached_entry = storage.get_cached_tailor(cache_hash)
    if cached_entry is not None:
        storage.save_working_tex(cached_entry.working_tex)
        return (
            selected_model,
            cache_hash,
            TailorResult(
                working_tex=cached_entry.working_tex,
                model_id=selected_model,
                cache_hash=cache_hash,
                cached=True,
                usage=TokenUsage(),
            ),
        )

    if not settings.gemini_api_key:
        raise TailorServiceError(
            "GEMINI_API_KEY is not configured. Add it to your .env file to tailor resumes."
        )

    return selected_model, cache_hash, None


def _build_genai_client(
    api_key: str,
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> genai.Client:
    if client_factory is not None:
        return client_factory(api_key)
    # Disable the SDK's default 5-attempt (up to 450s) retry storm on stalled streams/timeouts;
    # the frontend explicitly handles bounded fallback to /api/tailor.
    return genai.Client(
        api_key=api_key,
        http_options={"retry_options": {"attempts": 1}},
    )


def _build_generation_config(selected_model: str, settings: Settings) -> dict[str, object]:
    generation_config: dict[str, object] = {
        "thinking_level": settings.thinking_level,
        "max_output_tokens": settings.max_output_tokens,
    }
    if _supports_sampling_temperature(selected_model):
        generation_config["temperature"] = settings.temperature
    return generation_config


def tailor_resume(
    *,
    base_tex: str,
    compacted_jd: str,
    model_id: str,
    storage: Storage,
    settings: Settings,
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> TailorResult:
    """Tailor locked base_tex against compacted_jd, returning cached result on hash hit."""
    selected_model, cache_hash, cached_result = _prepare_tailor_inputs(
        base_tex=base_tex,
        compacted_jd=compacted_jd,
        model_id=model_id,
        storage=storage,
        settings=settings,
    )
    if cached_result is not None:
        return cached_result

    client = _build_genai_client(settings.gemini_api_key, client_factory)

    preamble, body = split_latex_preamble(base_tex)
    user_prompt = f"BASE_BODY:\n{body}\n\nCOMPACTED_JD:\n{compacted_jd}"

    try:
        interaction = client.interactions.create(
            model=selected_model,
            system_instruction=SYSTEM_INSTRUCTION,
            input=user_prompt,
            generation_config=_build_generation_config(selected_model, settings),
            store=False,
            timeout=75.0,
        )
    except Exception as exc:
        raise TailorServiceError(f"Gemini API call failed: {exc}") from exc

    raw_output = interaction.output_text or ""
    cleaned_tex = merge_latex_body(preamble, raw_output, base_tex)
    usage = _extract_usage(interaction)

    storage.save_cached_tailor(
        cache_hash=cache_hash,
        model_id=selected_model,
        base_tex=base_tex,
        compacted_jd=compacted_jd,
        working_tex=cleaned_tex,
    )
    storage.save_working_tex(cleaned_tex)

    return TailorResult(
        working_tex=cleaned_tex,
        model_id=selected_model,
        cache_hash=cache_hash,
        cached=False,
        usage=usage,
    )


def tailor_resume_stream(
    *,
    base_tex: str,
    compacted_jd: str,
    model_id: str,
    storage: Storage,
    settings: Settings,
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> Iterator[TailorStreamEvent]:
    """Stream partial tailored LaTeX chunks in real time, then yield final TailorResult."""
    selected_model, cache_hash, cached_result = _prepare_tailor_inputs(
        base_tex=base_tex,
        compacted_jd=compacted_jd,
        model_id=model_id,
        storage=storage,
        settings=settings,
    )
    if cached_result is not None:
        yield TailorStreamEvent(
            event_type="done",
            partial_tex=cached_result.working_tex,
            result=cached_result,
        )
        return

    client = _build_genai_client(settings.gemini_api_key, client_factory)

    preamble, body = split_latex_preamble(base_tex)
    user_prompt = f"BASE_BODY:\n{body}\n\nCOMPACTED_JD:\n{compacted_jd}"
    chunks: list[str] = []
    final_usage = TokenUsage()

    try:
        stream = client.interactions.create(
            model=selected_model,
            system_instruction=SYSTEM_INSTRUCTION,
            input=user_prompt,
            generation_config=_build_generation_config(selected_model, settings),
            store=False,
            stream=True,
            timeout=50.0,
        )
        for event in stream:
            ev_type = getattr(event, "event_type", None)
            if ev_type == "step.delta":
                delta = getattr(event, "delta", None)
                if getattr(delta, "type", None) == "text":
                    piece = getattr(delta, "text", "") or ""
                    if piece:
                        chunks.append(piece)
                        preview = _FENCE_START_RE.sub("", "".join(chunks))
                        yield TailorStreamEvent(
                            event_type="delta",
                            partial_tex=f"{preamble}{preview}",
                        )
            elif ev_type == "interaction.completed":
                completed_interaction = getattr(event, "interaction", None)
                if completed_interaction is not None:
                    final_usage = _extract_usage(completed_interaction)
    except Exception as exc:
        raise TailorServiceError(f"Gemini streaming call failed: {exc}") from exc

    cleaned_tex = merge_latex_body(preamble, "".join(chunks), base_tex)
    storage.save_cached_tailor(
        cache_hash=cache_hash,
        model_id=selected_model,
        base_tex=base_tex,
        compacted_jd=compacted_jd,
        working_tex=cleaned_tex,
    )
    storage.save_working_tex(cleaned_tex)

    yield TailorStreamEvent(
        event_type="done",
        partial_tex=cleaned_tex,
        result=TailorResult(
            working_tex=cleaned_tex,
            model_id=selected_model,
            cache_hash=cache_hash,
            cached=False,
            usage=final_usage,
        ),
    )
