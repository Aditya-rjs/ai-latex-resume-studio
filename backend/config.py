"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv

load_dotenv()

SUPPORTED_MODELS: Tuple[dict[str, str], ...] = (
    {
        "id": "gemini-helium",
        "label": "Gemini Helium (Balanced Default)",
        "description": "Fast, token-efficient balanced default for crisp LaTeX tailoring.",
    },
    {
        "id": "gemini-4-hydrogen",
        "label": "Gemini 4 Hydrogen (Balanced · 2nd Default)",
        "description": "Balanced Gemini 4 intelligence as secondary default.",
    },
    {
        "id": "gemini-3.8-flash",
        "label": "Gemini 3.8 Flash (High Speed)",
        "description": "Ultra-fast Flash model optimized for structured edits.",
    },
    {
        "id": "gemini-4-neon",
        "label": "Gemini 4 Neon (Frontier Fast)",
        "description": "Frontier-level intelligence with rapid end-to-end completion.",
    },
    {
        "id": "gemini-4-carbon",
        "label": "Gemini 4 Carbon (Deep Reasoning)",
        "description": "Strongest reasoning model for complex technical role alignment.",
    },
)

ALLOWED_MODEL_IDS: Tuple[str, ...] = tuple(item["id"] for item in SUPPORTED_MODELS)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for the backend service."""

    gemini_api_key: str
    default_model: str
    thinking_level: str
    max_output_tokens: int
    temperature: float
    jd_max_compacted_chars: int
    database_path: Path
    tectonic_path: str
    cors_origins: Tuple[str, ...]


def get_settings() -> Settings:
    """Build settings from environment variables with safe defaults."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    default_model = os.getenv("GEMINI_MODEL", "gemini-helium").strip()
    if default_model not in ALLOWED_MODEL_IDS:
        default_model = "gemini-helium"

    thinking_level = os.getenv("GEMINI_THINKING_LEVEL", "low").strip().lower()
    if thinking_level not in {"low", "medium", "high"}:
        thinking_level = "low"

    raw_origins = os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    cors_origins = tuple(
        origin.strip() for origin in raw_origins.split(",") if origin.strip()
    )

    return Settings(
        gemini_api_key=api_key,
        default_model=default_model,
        thinking_level=thinking_level,
        max_output_tokens=int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "8192")),
        temperature=float(os.getenv("GEMINI_TEMPERATURE", "0.15")),
        jd_max_compacted_chars=int(os.getenv("JD_MAX_COMPACTED_CHARS", "6000")),
        database_path=Path(os.getenv("DATABASE_PATH", "./data/resume_tailor.db")),
        tectonic_path=os.getenv("TECTONIC_PATH", "tectonic").strip() or "tectonic",
        cors_origins=cors_origins,
    )
