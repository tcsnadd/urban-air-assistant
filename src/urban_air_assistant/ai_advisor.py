"""
ai_advisor.py — Gemini-powered personalised air-quality advisor.

Key design decisions
--------------------
* API key loaded from environment variable first (python-dotenv), then
  st.secrets (Streamlit Cloud) — never hardcoded.
* All user-supplied text is sanitised before being embedded in the prompt.
* A clean deterministic fallback is returned when the key is absent, invalid,
  or the API is rate-limited — the app never crashes.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from dotenv import load_dotenv

if TYPE_CHECKING:
    from urban_air_assistant.air_quality import AirQualitySnapshot, ImpactMetrics

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_CITY_LEN = 60
_SAFE_TEXT_RE = re.compile(r"^[A-Za-z\u0900-\u097F\s\-\.\',/]{1,120}$")

SUPPORTED_LANGUAGES = ("English", "Hindi", "Telugu")
SENSITIVITY_OPTIONS = ("General", "Kids", "Elderly", "Asthma")
COMMUTE_MODES = (
    "Car (Petrol)",
    "Car (Diesel)",
    "Motorcycle",
    "Bus",
    "Metro/Train",
    "Bicycle",
    "Walking",
    "Electric Vehicle",
)

_FALLBACK_TEMPLATE = """\
## ⚠️ AI Advisor Offline

The Gemini API is currently unavailable (key missing, invalid, or rate-limited).
Here is a general evidence-based plan based on your AQI of **{aqi}** ({category}):

### (a) Low-Emission Daily Routine
- Schedule outdoor activities during the best ventilation window: **{window}**.
- Wear an N95/FFP2 mask when AQI > 150.
- Avoid peak traffic hours for outdoor exercise.

### (b) Low-Cost Indoor Air Quality Hacks
- Keep windows closed during high-AQI hours (10:00–18:00 typically).
- Use wet mopping instead of dry sweeping to trap PM2.5.
- Place air-purifying plants (e.g. spider plant, peace lily) in living areas.
- Avoid burning incense, candles, or agarbatti indoors.

### (c) Sustainable Alternatives
- Replace {commute_mode} with Metro/Train to save **{co2_saved:.1f} kg CO₂/month**.
- Switch to electric cooking to eliminate indoor PM2.5 from gas stoves.
- Use a bicycle for trips under 5 km.

### (d) Direct Impact Explanation
Your current commute emits **{daily_co2:.2f} kg CO₂/day** ({monthly_co2:.1f} kg/month).
At PM2.5 of {pm25:.1f} µg/m³, you are exposed to roughly **{cigarettes:.1f} cigarette-equivalents/day**.
{purifier_note}
"""


# ---------------------------------------------------------------------------
# API key loading
# ---------------------------------------------------------------------------


def _load_api_key() -> str | None:
    """
    Load GEMINI_API_KEY with dual-source strategy:
    1. Environment variable (populated via python-dotenv from .env file).
    2. st.secrets (Streamlit Cloud deployment).
    Returns None if neither source has the key.
    """
    load_dotenv()
    key = os.getenv("GEMINI_API_KEY")
    if key:
        return key.strip()

    # Attempt Streamlit secrets (only available when running under Streamlit)
    try:
        import streamlit as st  # noqa: PLC0415

        key = st.secrets.get("GEMINI_API_KEY")  # type: ignore[attr-defined]
        if key:
            return str(key).strip()
    except Exception:  # noqa: BLE001
        pass

    return None


# ---------------------------------------------------------------------------
# Input sanitisation helpers
# ---------------------------------------------------------------------------


def _sanitize_short_text(value: str, field_name: str, max_len: int = 60) -> str:
    """Strip and validate a short text field."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} must be {max_len} characters or fewer.")
    return cleaned


def _sanitize_enum(value: str, allowed: tuple[str, ...], field_name: str) -> str:
    """Ensure *value* is one of the *allowed* options."""
    if value not in allowed:
        raise ValueError(
            f"Invalid {field_name} '{value}'. Must be one of: {', '.join(allowed)}."
        )
    return value


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------


def _build_prompt(
    snapshot: AirQualitySnapshot,
    metrics: ImpactMetrics,
    city: str,
    sensitivity: str,
    has_purifier: bool,
    commute_mode: str,
    commute_km: float,
    language: str,
) -> str:
    purifier_status = "installed" if has_purifier else "not installed"
    language_instruction = (
        f"Respond entirely in {language}. "
        if language != "English"
        else ""
    )
    return f"""\
{language_instruction}You are an expert urban air-quality and sustainability advisor for Indian cities.

CURRENT AIR QUALITY in {city}:
- CPCB AQI: {snapshot.aqi} ({snapshot.aqi_category})
- PM2.5: {snapshot.pm25:.1f} µg/m³  |  PM10: {snapshot.pm10:.1f} µg/m³
- NO₂: {snapshot.no2:.1f} µg/m³     |  Ozone: {snapshot.ozone:.1f} µg/m³
- Best ventilation window today: {snapshot.best_ventilation_window}
- Cigarette-equivalent exposure: {snapshot.cigarette_equivalent:.1f} cigarettes/day

HOUSEHOLD PROFILE:
- Sensitivity group: {sensitivity}
- Air purifier: {purifier_status}
- Commute: {commute_mode}, {commute_km:.1f} km one-way

IMPACT METRICS:
- Daily CO₂ from commute: {metrics.daily_co2_kg:.2f} kg
- Monthly CO₂ from commute: {metrics.monthly_co2_kg:.1f} kg
- If switched to Metro/Train: {metrics.alternative_co2_kg:.1f} kg/month
- Potential CO₂ savings: {metrics.co2_saved_monthly_kg:.1f} kg/month
- Indoor PM2.5 improvement with purifier: {metrics.indoor_improvement_pct:.0f}%
- Health risk: {metrics.health_risk_label} — {metrics.health_risk_detail}

Provide a concise, actionable personalised air-quality plan with EXACTLY these four sections.
Tailor advice specifically for the {sensitivity} sensitivity group and current AQI level.
Ground every recommendation in the numbers above.

## (a) Low-Emission Daily Routine
(3–5 specific time-of-day actions)

## (b) Low-Cost Indoor Air Quality Hacks
(3–5 practical, budget-friendly tips)

## (c) Sustainable Alternatives
(2–3 specific alternatives with estimated CO₂ impact numbers)

## (d) Direct Impact Explanation
(2–3 sentences explaining the calculated numbers in plain language, tailored to {sensitivity} group)
"""


# ---------------------------------------------------------------------------
# Main advisor function
# ---------------------------------------------------------------------------


def get_ai_advice(
    snapshot: AirQualitySnapshot,
    metrics: ImpactMetrics,
    city: str,
    sensitivity: str = "General",
    has_purifier: bool = False,
    commute_mode: str = "Car (Petrol)",
    commute_km: float = 10.0,
    language: str = "English",
) -> str:
    """
    Generate a personalised air-quality plan using the Gemini API.

    Returns a Markdown-formatted string.  Falls back to a deterministic
    template if the API key is missing, invalid, or the API returns an error.
    """
    # --- Input sanitisation ---
    city = _sanitize_short_text(city, "City name", _MAX_CITY_LEN)
    sensitivity = _sanitize_enum(sensitivity, SENSITIVITY_OPTIONS, "sensitivity")
    commute_mode = _sanitize_enum(commute_mode, COMMUTE_MODES, "commute mode")
    language = _sanitize_enum(language, SUPPORTED_LANGUAGES, "language")
    commute_km = max(0.0, float(commute_km))

    api_key = _load_api_key()
    if not api_key:
        return _build_fallback(snapshot, metrics, commute_mode)

    prompt = _build_prompt(
        snapshot, metrics, city, sensitivity, has_purifier,
        commute_mode, commute_km, language,
    )

    try:
        from google import genai  # noqa: PLC0415

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
        )
        return response.text or _build_fallback(snapshot, metrics, commute_mode)
    except Exception as exc:  # noqa: BLE001
        # Rate limit, auth error, network issue — degrade gracefully
        fallback = _build_fallback(snapshot, metrics, commute_mode)
        return f"{fallback}\n\n---\n*AI unavailable: {type(exc).__name__}*"


# ---------------------------------------------------------------------------
# Fallback builder
# ---------------------------------------------------------------------------


def _build_fallback(
    snapshot: AirQualitySnapshot,
    metrics: ImpactMetrics,
    commute_mode: str,
) -> str:
    purifier_note = (
        "With your air purifier running, indoor PM2.5 is reduced by ~80%."
        if metrics.indoor_improvement_pct > 0
        else "Consider a HEPA air purifier — it typically reduces indoor PM2.5 by ~80%."
    )
    return _FALLBACK_TEMPLATE.format(
        aqi=snapshot.aqi,
        category=snapshot.aqi_category,
        window=snapshot.best_ventilation_window,
        commute_mode=commute_mode,
        co2_saved=metrics.co2_saved_monthly_kg,
        daily_co2=metrics.daily_co2_kg,
        monthly_co2=metrics.monthly_co2_kg,
        pm25=snapshot.pm25,
        cigarettes=snapshot.cigarette_equivalent,
        purifier_note=purifier_note,
    )
