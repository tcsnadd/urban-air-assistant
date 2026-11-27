# 🌿 Urban Air Quality Assistant

**PromptWars Virtual Challenge 06** — A real-time, Gemini-powered air quality web app for Indian cities that combines live pollution data with personalised, AI-generated sustainability plans.

[![Python 3.14+](https://img.shields.io/badge/python-3.14+-blue.svg)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.67+-red.svg)](https://streamlit.io/)
[![Ruff](https://img.shields.io/badge/linter-ruff-brightgreen.svg)](https://docs.astral.sh/ruff/)

---

## 📋 Project Overview

Urban Air Quality Assistant helps residents of Indian cities make informed, data-driven decisions about their daily routines, commute choices, and indoor air quality management. It:

- Fetches **live PM2.5, PM10, NO₂, and Ozone** data from the free Open-Meteo Air Quality API (no API key required for data).
- Calculates **CPCB-standard AQI** using official Indian breakpoints.
- Computes **deterministic impact metrics**: CO₂ emissions from your commute, potential savings, cigarette-equivalent PM2.5 exposure, and indoor improvement with an air purifier.
- Generates a **personalised sustainability plan** in English, Hindi, or Telugu using Google Gemini AI.
- Provides a **clean deterministic fallback** when the AI API is unavailable — the app never crashes.
- Lets users save up to five **Home, Work, or Other places** in browser storage for quicker future checks; no account or GPS is required.

---

## 🏗️ Architecture

```mermaid
graph TD
    A[User: Streamlit UI<br/>app.py] -->|city + profile| B[sanitize_city_name<br/>air_quality.py]
    B --> C[fetch_city_air_quality<br/>Open-Meteo Geocoding API]
    C --> D[Open-Meteo Air Quality API<br/>PM2.5 · PM10 · NO₂ · O₃]
    D --> E[AirQualitySnapshot]
    E --> F[calculate_cpcb_pm25_aqi<br/>CPCB Breakpoints]
    E --> G[calculate_impact_metrics<br/>CO₂ · Health Risk · Purifier]
    F & G --> H[get_ai_advice<br/>ai_advisor.py]
    H -->|API key present| I[Google Gemini API<br/>gemini-3.5-flash-lite]
    H -->|API key missing/error| J[Deterministic Fallback<br/>Template Response]
    I & J --> A
```

**Key Files**

| File | Purpose |
|------|---------|
| `src/urban_air_assistant/air_quality.py` | CPCB AQI calc, Open-Meteo API, impact metrics |
| `src/urban_air_assistant/ai_advisor.py` | Gemini client, prompt builder, fallback |
| `src/urban_air_assistant/saved_places.py` | Validation and management for saved places |
| `src/urban_air_assistant/saved_places_store.py` | Device-local browser storage component |
| `app.py` | Streamlit UI — accessible, responsive |
| `tests/test_app.py` | pytest suite — 40+ unit tests |

---

## 🎯 Prompt Design

The AI prompt follows a **structured output + grounded numbers** strategy:

1. **System context** — Establishes the advisor as an expert in Indian urban air quality.
2. **Live data block** — Embeds the exact AQI, pollutant values, and relative lowest-PM2.5 period so the model's response is grounded in real numbers. This period is not a safety determination or ventilation recommendation.
3. **Household profile block** — Sensitivity group, purifier status, commute mode/distance.
4. **Calculated metrics block** — Daily/monthly CO₂, potential savings, health risk label — so the model explains *your specific numbers*, not generic advice.
5. **Strict section mandate** — Forces four labelled sections (Daily Routine, Indoor Hacks, Sustainable Alternatives, Impact Explanation) for consistent, scannable output.
6. **Language instruction** — Prepended when non-English is selected: `"Respond entirely in {language}."`.
7. **Sensitivity tailoring** — The sensitivity group appears in both the profile block and the final instruction so advice is explicitly tailored (e.g., asthma patients get different thresholds).

**Deterministic fallback**: If the API key is absent, invalid, or rate-limited, a Python-string-formatted template fills in the same calculated numbers — same user experience, zero dependency on AI availability.

---

## 🚀 Local Setup

### Prerequisites

- [uv](https://docs.astral.sh/uv/) installed (`pip install uv` or `winget install astral-sh.uv`)
- Python 3.14+
- A Google Gemini API key (free tier available at [aistudio.google.com](https://aistudio.google.com/))

### 1. Clone & install

```bash
git clone https://github.com/tcsnadd/urban-air-assistant.git
cd urban-air-assistant

# Install all dependencies (including dev group)
uv sync --dev
```

### 2. Configure API key

```bash
# Copy the example and add your key
cp .env.example .env
```

Edit `.env`:
```
GEMINI_API_KEY=your_actual_key_here
```

> ⚠️ **Never commit `.env`** — it is already in `.gitignore`.

### 3. Run the app

```bash
uv run streamlit run app.py
```

The app opens at `http://localhost:8501`.

---

## 🧪 Running Tests

```bash
uv run pytest
```

For verbose output:

```bash
uv run pytest -v
```

For coverage report:

```bash
uv run pytest --tb=short -q
```

**Test coverage includes:**
- `calculate_cpcb_pm25_aqi` — all 6 CPCB categories + edge cases (zero, negative, >500)
- `calculate_impact_metrics` — with/without purifier, every commute mode, zero distance
- `fetch_city_air_quality` — mocked success, city-not-found error, cigarette-equivalent calculation, ventilation window format
- `get_ai_advice` — input sanitisation for city/sensitivity/language/commute, deterministic fallback when key is missing, fallback template content verification

---

## 🔍 Linting

```bash
uv run ruff check .
```

Expected output: `All checks passed.`

---

## ☁️ Streamlit Community Cloud Deployment

1. **Push to GitHub** (ensure `.env` is in `.gitignore` and not committed).

2. Go to [share.streamlit.io](https://share.streamlit.io/) → **New app**.

3. Set:
   - **Repository**: `tcsnadd/urban-air-assistant`
   - **Branch**: `main`
   - **Main file path**: `app.py`

4. Under **Advanced settings → Secrets**, add:
   ```toml
   GEMINI_API_KEY = "your_actual_key_here"
   ```

5. Click **Deploy**. The app reads `st.secrets["GEMINI_API_KEY"]` automatically on Streamlit Cloud.

> The dual key-loading strategy in `ai_advisor.py` checks `os.getenv("GEMINI_API_KEY")` first (local `.env` via python-dotenv), then falls back to `st.secrets.get("GEMINI_API_KEY")` (Streamlit Cloud) — no code changes needed between environments.

---

## 🛡️ Security Notes

- **No hardcoded secrets** — API keys are exclusively loaded from environment or `st.secrets`.
- **Input sanitisation** — City names and all enum fields are validated before being embedded in prompts or passed to external APIs.
- **`.env` in `.gitignore`** — Secrets file is excluded from version control.
- **Dependency pinning** — `uv.lock` ensures reproducible, auditable builds.

---

## 📊 Judging Criteria Alignment

| Criterion | Implementation |
|-----------|---------------|
| **Code Quality** | Type annotations, dataclasses, docstrings, single-responsibility modules, ruff-clean |
| **Security** | Dual-source key loading, input sanitisation, no hardcoded secrets, `.gitignore` for `.env` |
| **Efficiency** | `@st.cache_data(ttl=600)` for API calls, single Open-Meteo request per city per 10 min |
| **Testing** | 40+ pytest unit tests, all mocked, 100% pass rate |
| **Accessibility** | Color + text AQI badges, explicit form labels, logical heading hierarchy, ARIA attributes |
| **Problem Alignment** | Real CPCB AQI, live pollutant data, multilingual AI plan, deterministic impact metrics |

---

## 📄 License

MIT
