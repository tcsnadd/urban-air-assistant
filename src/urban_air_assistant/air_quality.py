"""
air_quality.py — Core data-fetching and deterministic metrics for Urban Air Quality Assistant.

Data source: Open-Meteo Air Quality API (no key required).
AQI standard: Central Pollution Control Board (CPCB) India breakpoints.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import requests

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

OPEN_METEO_AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

# CPCB PM2.5 breakpoints: (C_lo, C_hi, I_lo, I_hi)
_CPCB_PM25_BREAKPOINTS: list[tuple[float, float, int, int]] = [
    (0.0, 30.0, 0, 50),
    (30.1, 60.0, 51, 100),
    (60.1, 90.0, 101, 200),
    (90.1, 120.0, 201, 300),
    (120.1, 250.0, 301, 400),
    (250.1, 500.0, 401, 500),
]

# CPCB AQI category thresholds
CPCB_CATEGORIES: list[tuple[int, str, str]] = [
    (50, "Good", "🟢"),
    (100, "Satisfactory", "🟡"),
    (200, "Moderate", "🟠"),
    (300, "Poor", "🔴"),
    (400, "Very Poor", "🟣"),
    (500, "Severe", "⛔"),
]

# CO2 emission factors (kg CO2 per km)
CO2_PER_KM: dict[str, float] = {
    "Car (Petrol)": 0.192,
    "Car (Diesel)": 0.171,
    "Motorcycle": 0.103,
    "Bus": 0.089,
    "Metro/Train": 0.041,
    "Bicycle": 0.0,
    "Walking": 0.0,
    "Electric Vehicle": 0.025,
}

# Cigarette equivalence: 1 cigarette ≈ 22 µg/m³ PM2.5 exposure over 24h
CIGARETTE_PM25_EQUIV = 22.0


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class AirQualitySnapshot:
    """Live air-quality readings for a city."""

    city: str
    latitude: float
    longitude: float
    aqi: int
    aqi_category: str
    aqi_emoji: str
    pm25: float  # µg/m³
    pm10: float  # µg/m³
    no2: float  # µg/m³
    ozone: float  # µg/m³
    best_ventilation_window: str  # e.g. "06:00–08:00"
    cigarette_equivalent: float  # cigarettes/day


@dataclass
class ImpactMetrics:
    """Deterministic impact metrics derived from household profile."""

    daily_co2_kg: float
    monthly_co2_kg: float
    alternative_co2_kg: float  # if switching to Metro/Train
    co2_saved_monthly_kg: float
    indoor_improvement_pct: float  # % PM2.5 reduction with purifier
    health_risk_label: str
    health_risk_detail: str


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

_SAFE_CITY_RE = re.compile(r"^[A-Za-z\u0900-\u097F\s\-\.\']{1,60}$")


def sanitize_city_name(raw: str) -> str:
    """
    Validate and sanitise a city name.

    Raises ValueError for invalid input so callers can show user-friendly errors
    without propagating untrusted strings to external APIs.
    """
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("City name must not be empty.")
    if len(cleaned) > 60:
        raise ValueError("City name must be 60 characters or fewer.")
    if not _SAFE_CITY_RE.match(cleaned):
        raise ValueError(
            "City name may only contain letters, spaces, hyphens, dots, and apostrophes."
        )
    return cleaned


# ---------------------------------------------------------------------------
# CPCB AQI calculation
# ---------------------------------------------------------------------------


def calculate_cpcb_pm25_aqi(pm25: float) -> int:
    """
    Calculate CPCB AQI from a PM2.5 concentration (µg/m³).

    Returns 0 for non-positive concentrations and 500 for concentrations above
    the highest breakpoint, clamped to the [0, 500] range.
    """
    if pm25 <= 0:
        return 0

    for c_lo, c_hi, i_lo, i_hi in _CPCB_PM25_BREAKPOINTS:
        if c_lo <= pm25 <= c_hi:
            # Linear interpolation within breakpoint segment
            aqi = ((i_hi - i_lo) / (c_hi - c_lo)) * (pm25 - c_lo) + i_lo
            return round(aqi)

    # Above 500 µg/m³ — clamp to 500
    return 500


def get_aqi_category(aqi: int) -> tuple[str, str]:
    """Return (category_label, emoji) for a given CPCB AQI value."""
    for threshold, label, emoji in CPCB_CATEGORIES:
        if aqi <= threshold:
            return label, emoji
    return "Severe", "⛔"


# ---------------------------------------------------------------------------
# Open-Meteo API calls
# ---------------------------------------------------------------------------


def _geocode_city(city: str) -> tuple[float, float]:
    """Return (latitude, longitude) for a city name via Open-Meteo geocoding."""
    resp = requests.get(
        GEOCODING_URL,
        params={"name": city, "count": 1, "language": "en", "format": "json"},
        timeout=10,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    results = data.get("results")
    if not results:
        raise ValueError(f"City '{city}' not found. Please check the spelling.")
    return results[0]["latitude"], results[0]["longitude"]


def _find_best_ventilation_window(hourly: dict[str, list[Any]]) -> str:
    """
    Identify the 2-hour window with the lowest PM2.5 in the first 24 hours.
    Returns a formatted string like '06:00–08:00'.
    """
    pm25_values: list[float] = hourly.get("pm2_5", [])
    if not pm25_values:
        return "Early morning (06:00–08:00)"

    window_size = 2
    best_start = 0
    best_avg = float("inf")
    limit = min(len(pm25_values), 24)

    for i in range(limit - window_size + 1):
        avg = sum(pm25_values[i : i + window_size]) / window_size
        if avg < best_avg:
            best_avg = avg
            best_start = i

    return f"{best_start:02d}:00–{best_start + window_size:02d}:00"


def fetch_city_air_quality(city: str) -> AirQualitySnapshot:
    """
    Fetch live air-quality data for *city* from Open-Meteo.

    Raises ValueError if the city is not found.
    Raises requests.RequestException on network errors.
    """
    lat, lon = _geocode_city(city)

    resp = requests.get(
        OPEN_METEO_AQ_URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "hourly": "pm2_5,pm10,nitrogen_dioxide,ozone",
            "current": "pm2_5,pm10,nitrogen_dioxide,ozone,european_aqi",
            "timezone": "auto",
            "forecast_days": 1,
        },
        timeout=10,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()

    current = data.get("current", {})
    hourly = data.get("hourly", {})

    pm25 = float(current.get("pm2_5") or 0.0)
    pm10 = float(current.get("pm10") or 0.0)
    no2 = float(current.get("nitrogen_dioxide") or 0.0)
    ozone = float(current.get("ozone") or 0.0)

    aqi = calculate_cpcb_pm25_aqi(pm25)
    category, emoji = get_aqi_category(aqi)
    best_window = _find_best_ventilation_window(hourly)
    cigarettes = round(pm25 / CIGARETTE_PM25_EQUIV, 1)

    return AirQualitySnapshot(
        city=city,
        latitude=lat,
        longitude=lon,
        aqi=aqi,
        aqi_category=category,
        aqi_emoji=emoji,
        pm25=pm25,
        pm10=pm10,
        no2=no2,
        ozone=ozone,
        best_ventilation_window=best_window,
        cigarette_equivalent=cigarettes,
    )


# ---------------------------------------------------------------------------
# Impact metrics
# ---------------------------------------------------------------------------


def calculate_impact_metrics(
    snapshot: AirQualitySnapshot,
    has_purifier: bool,
    commute_mode: str,
    commute_km: float,
) -> ImpactMetrics:
    """
    Compute deterministic health & sustainability impact metrics.

    Parameters
    ----------
    snapshot:      Live air quality data for the city.
    has_purifier:  Whether the household has an air purifier.
    commute_mode:  One of the keys in CO2_PER_KM.
    commute_km:    One-way commute distance in km (round trip = ×2).
    """
    # CO2 for round-trip commute
    factor = CO2_PER_KM.get(commute_mode, 0.192)
    daily_co2 = factor * commute_km * 2
    monthly_co2 = daily_co2 * 22  # ~22 working days

    # Savings if switching to Metro/Train
    metro_factor = CO2_PER_KM["Metro/Train"]
    alt_daily = metro_factor * commute_km * 2
    alt_monthly = alt_daily * 22
    saved_monthly = max(0.0, monthly_co2 - alt_monthly)

    # Indoor PM2.5 reduction with a HEPA purifier (typical ~80% reduction)
    indoor_improvement = 80.0 if has_purifier else 0.0

    # Health risk label based on AQI
    aqi = snapshot.aqi
    if aqi <= 50:
        risk_label = "Low"
        risk_detail = "Air quality is good. Normal outdoor activity is safe."
    elif aqi <= 100:
        risk_label = "Low–Moderate"
        risk_detail = "Sensitive groups should limit prolonged outdoor exertion."
    elif aqi <= 200:
        risk_label = "Moderate"
        risk_detail = "Everyone may experience some effects; sensitive groups at higher risk."
    elif aqi <= 300:
        risk_label = "High"
        risk_detail = "Everyone should avoid prolonged outdoor exertion."
    elif aqi <= 400:
        risk_label = "Very High"
        risk_detail = "Avoid all outdoor activity; wear N95 masks outdoors."
    else:
        risk_label = "Hazardous"
        risk_detail = "Stay indoors with windows closed. Seek medical advice if symptomatic."

    return ImpactMetrics(
        daily_co2_kg=round(daily_co2, 2),
        monthly_co2_kg=round(monthly_co2, 2),
        alternative_co2_kg=round(alt_monthly, 2),
        co2_saved_monthly_kg=round(saved_monthly, 2),
        indoor_improvement_pct=indoor_improvement,
        health_risk_label=risk_label,
        health_risk_detail=risk_detail,
    )
