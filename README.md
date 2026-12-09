---
title: Ai Latex Resume Studio
emoji: 📄
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Tailor your Overleaf LaTeX resume to any Job Description
---

# LaTeX Resume Tailor

A full-stack Overleaf-style web application that tailors a locked base LaTeX resume to any Job Description using Google Gemini (`google-genai`), while enforcing strict AI token-optimization guardrails and local `tectonic` PDF compilation.

## Key Features & Guardrails

1. **Locked Base LaTeX (`base_tex`)**: Persisted in local SQLite (`data/resume_tailor.db`). Every JD tailoring run reads strictly from `base_tex`—never from previously tailored outputs. Only clicking **Update Base LaTeX → Save Base LaTeX** overwrites it.
2. **Editable Working Buffer (`working_tex`)**: AI-tailored or manually edited LaTeX lives in a separate buffer so you can tweak wording, recompile, and download PDFs without altering `base_tex`.
3. **Multi-Format JD Ingestion**: Accepts raw pasted text plus `.txt`/`.md`, `.pdf`, `.docx`, and `.jpg`/`.jpeg`/`.png` uploads.
4. **Strict Token Optimization**:
   - **Deterministic JD Compaction**: Strips EEO disclaimers, benefits/perks fluff, URLs, and duplicate lines locally before calling Gemini.
   - **SHA-256 Result Caching**: Hashes `(base_tex, compacted_jd, model_id)` in SQLite. Identical submissions return immediately with **0 AI tokens**. Duplicate JD image uploads are also cached by image SHA-256.
   - **Zero-AI Recompile**: Clicking **Recompile** or editing in Monaco runs local `tectonic` only—never calls an AI model.
   - **Low-Overhead Prompting**: Uses concise `system_instruction`, `thinking_level="low"`, `store=False`, and `temperature=0.15` (on legacy models; Gemini 4 / 3.6+ deprecates sampling params in favor of `thinking_level`).
5. **Configurable Gemini Models**: Switch via `.env` (`GEMINI_MODEL`) or the UI dropdown between:
   - `gemini-4-hydrogen` (default)
   - `gemini-3.8-flash`
   - `gemini-4-neon`
   - `gemini-4-carbon`

## Project Structure

```text
latex-resume-tailor/
├── .env.example
├── requirements.txt
├── README.md
├── backend/
│   ├── __init__.py
│   ├── config.py          # Environment config & supported Gemini models
│   ├── main.py            # FastAPI routes (/api/base-tex, /api/working-tex, /api/tailor, /api/recompile, /api/health)
│   ├── storage.py         # SQLite store for base_tex, working_tex, and SHA-256 caches
│   ├── jd_parser.py       # Multi-format JD extraction (.txt, .pdf, .docx, image) & local compaction
│   ├── tailor_service.py  # google-genai Interactions API client & LaTeX response cleaning
│   └── compiler.py        # Isolated local tectonic PDF compiler & error parser
├── tests/                 # Pytest suite for parser, cache, tailor service, compiler, and API routes
└── frontend/              # React + Vite + TypeScript + Monaco Editor + pdfjs-dist viewer
```

## Prerequisites

1. **Python 3.11+**
2. **Node.js 20+ & npm**
3. **Tectonic** (local LaTeX-to-PDF engine)

### Installing Tectonic

- **Windows (Winget / Scoop / Chocolatey)**:
  ```powershell
  winget install Tectonic.Tectonic
  # or: scoop install tectonic
  # or: choco install tectonic
  ```
- **macOS (Homebrew)**:
  ```bash
  brew install tectonic
  ```
- **Linux**:
  ```bash
  curl --proto '=https' --tlsv1.2 -fsSL https://drop-sh.fullyjustified.net | sh
  ```
  Verify with `tectonic --version`. If installed outside `PATH`, set `TECTONIC_PATH` in `.env`.

## Setup & Running Locally

### 1. Backend

```powershell
cd latex-resume-tailor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=...
uvicorn backend.main:app --reload --port 8000
```

### 2. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

### 3. Running Tests

```powershell
pytest -v
```

## \$0 Free Deployment (Vercel Frontend + Hugging Face Spaces Backend)

### A. Deploy Backend on Hugging Face Spaces (\$0, 16 GB RAM)
1. Create a new **Space** on [huggingface.co/new-space](https://huggingface.co/new-space) with **SDK: Docker** and **Public** visibility.
2. Push this repository to your Space's Git URL (`https://huggingface.co/spaces/<hf-user>/<space-name>`), or link/sync it via GitHub Actions.
3. In **Space Settings → Variables and secrets**, add:
   - Secret: `GEMINI_API_KEY` = your Gemini API key
   - Variable: `GEMINI_MODEL` = `gemini-4-hydrogen`
   - Variable: `CORS_ORIGINS` = `https://your-app.vercel.app` (your Vercel URL after deploying step B)
4. Your backend API URL will be `https://<hf-user>-<space-name>.hf.space` (check `/api/health`).

### B. Deploy Frontend on Vercel (\$0)
1. Import `Aditya-rjs/ai-latex-resume-studio` in [vercel.com/new](https://vercel.com/new).
2. Set **Root Directory** to `frontend` and **Framework Preset** to `Vite`.
3. Add Environment Variable:
   - `VITE_API_BASE_URL` = `https://<hf-user>-<space-name>.hf.space`
4. Deploy and paste your live Vercel URL into `CORS_ORIGINS` on your Hugging Face Space.
