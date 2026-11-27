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
    (30.0, 60.0, 51, 100),
    (60.0, 90.0, 101, 200),
    (90.0, 120.0, 201, 300),
    (120.0, 250.0, 301, 400),
    (250.0, 500.0, 401, 500),
]

_CPCB_PM10_BREAKPOINTS: list[tuple[float, float, int, int]] = [
    (0.0, 50.0, 0, 50),
    (50.0, 100.0, 50, 100),
    (100.0, 250.0, 100, 200),
    (250.0, 350.0, 200, 300),
    (350.0, 430.0, 300, 400),
    (430.0, 500.0, 400, 500),
]

_CPCB_NO2_BREAKPOINTS: list[tuple[float, float, int, int]] = [
    (0.0, 40.0, 0, 50),
    (40.0, 80.0, 50, 100),
    (80.0, 180.0, 100, 200),
    (180.0, 280.0, 200, 300),
    (280.0, 400.0, 300, 400),
    (400.0, 1000.0, 400, 500),
]

_CPCB_OZONE_BREAKPOINTS: list[tuple[float, float, int, int]] = [
    (0.0, 50.0, 0, 50),
    (50.0, 100.0, 50, 100),
    (100.0, 168.0, 100, 200),
    (168.0, 208.0, 200, 300),
    (208.0, 748.0, 300, 400),
    (748.0, 1000.0, 400, 500),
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
    aqi: int | None
    aqi_category: str
    aqi_emoji: str
    pm25: float | None  # µg/m³
    pm10: float | None  # µg/m³
    no2: float | None  # µg/m³
    ozone: float | None  # µg/m³
    best_ventilation_window: str  # lowest relative 2-hour PM2.5 window
    cigarette_equivalent: float | None  # cigarettes/day
    hourly_times: list[str] | None = None  # "00:00" through "23:00"
    hourly_pm25: list[float] | None = None  # µg/m³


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

    return _calculate_cpcb_sub_index(pm25, _CPCB_PM25_BREAKPOINTS)


def _calculate_cpcb_sub_index(
    concentration: float,
    breakpoints: list[tuple[float, float, int, int]],
) -> int:
    """Calculate one CPCB pollutant sub-index without breakpoint gaps."""
    if concentration <= 0:
        return 0
    for c_lo, c_hi, i_lo, i_hi in breakpoints:
        if c_lo <= concentration <= c_hi:
            aqi = i_lo + ((i_hi - i_lo) * (concentration - c_lo) / (c_hi - c_lo))
            return round(aqi)
    return 500


def calculate_cpcb_overall_aqi(
    pm25: float | None = None,
    pm10: float | None = None,
    no2: float | None = None,
    ozone: float | None = None,
) -> int | None:
    """Return the maximum available CPCB pollutant sub-index."""
    sub_indices = []
    pollutants = (
        (pm25, _CPCB_PM25_BREAKPOINTS),
        (pm10, _CPCB_PM10_BREAKPOINTS),
        (no2, _CPCB_NO2_BREAKPOINTS),
        (ozone, _CPCB_OZONE_BREAKPOINTS),
    )
    for concentration, breakpoints in pollutants:
        if concentration is not None:
            sub_indices.append(_calculate_cpcb_sub_index(concentration, breakpoints))
    return max(sub_indices) if sub_indices else None


calculate_overall_cpcb_aqi = calculate_cpcb_overall_aqi


def get_aqi_category(aqi: int | None) -> tuple[str, str]:
    """Return (category_label, emoji) for a given CPCB AQI value."""
    if aqi is None:
        return "Unavailable", "⚪"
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
        params={
            "name": city,
            "count": 10,
            "language": "en",
            "format": "json",
            "countryCode": "IN",
        },
        timeout=10,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    results = data.get("results")
    if not results:
        raise ValueError(f"City '{city}' not found. Please check the spelling.")
    indian_result = next(
        (
            result
            for result in results
            if str(result.get("country_code", "")).upper() == "IN"
        ),
        None,
    )
    result = indian_result or results[0]
    return result["latitude"], result["longitude"]


def _parse_hourly_pm25(
    hourly: dict[str, Any],
) -> tuple[list[str], list[float]] | None:
    """Return validated 24-hour labels and PM2.5 values, or None."""
    times = hourly.get("time") if isinstance(hourly, dict) else None
    pm25_values = hourly.get("pm2_5") if isinstance(hourly, dict) else None
    if not isinstance(times, list) or not isinstance(pm25_values, list):
        return None
    if len(times) != 24 or len(pm25_values) != 24:
        return None

    labels: list[str] = []
    for time_value in times:
        if not isinstance(time_value, str):
            return None
        match = re.search(r"T(\d{2}):\d{2}", time_value)
        if match is None:
            return None
        hour = int(match.group(1))
        if hour < 0 or hour > 23:
            return None
        labels.append(f"{hour:02d}:00")

    if labels != [f"{hour:02d}:00" for hour in range(24)]:
        return None

    parsed_values: list[float] = []
    for value in pm25_values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        concentration = float(value)
        if concentration < 0:
            return None
        parsed_values.append(concentration)

    return labels, parsed_values


def prepare_hourly_pm25_chart_data(
    snapshot: AirQualitySnapshot,
) -> dict[str, list[str] | list[float]] | None:
    """Prepare chart columns only when complete, valid hourly data is available."""
    if snapshot.hourly_times is None or snapshot.hourly_pm25 is None:
        return None
    if len(snapshot.hourly_times) != 24 or len(snapshot.hourly_pm25) != 24:
        return None
    if snapshot.hourly_times != [f"{hour:02d}:00" for hour in range(24)]:
        return None
    concentrations: list[float] = []
    for value in snapshot.hourly_pm25:
        concentration = _parse_optional_float(value)
        if concentration is None:
            return None
        concentrations.append(concentration)
    return {
        "Hour": snapshot.hourly_times,
        "PM2.5 (µg/m³)": concentrations,
    }


def _parse_optional_float(value: Any) -> float | None:
    """Parse a finite, non-negative pollutant value or return None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    if parsed < 0 or parsed != parsed:
        return None
    if parsed in (float("inf"), float("-inf")):
        return None
    return parsed


def _find_best_ventilation_window(hourly: dict[str, Any] | None) -> str:
    """
    Identify the relative 2-hour PM2.5 minimum in the first 24 hours.

    The result is not a safety assessment or a recommendation to ventilate.
    """
    if not isinstance(hourly, dict):
        return "Unavailable"
    pm25_values = hourly.get("pm2_5")
    if not isinstance(pm25_values, list):
        return "Unavailable"

    window_size = 2
    best_start = 0
    best_avg = float("inf")
    limit = min(len(pm25_values), 24)

    for i in range(limit - window_size + 1):
        window = pm25_values[i : i + window_size]
        valid_values = [_parse_optional_float(value) for value in window]
        if any(value is None for value in valid_values):
            continue
        if len(valid_values) != window_size:
            continue
        avg = sum(value for value in valid_values if value is not None) / window_size
        if avg < best_avg:
            best_avg = avg
            best_start = i

    if best_avg == float("inf"):
        return "Unavailable"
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

    pm25 = _parse_optional_float(current.get("pm2_5"))
    pm10 = _parse_optional_float(current.get("pm10"))
    no2 = _parse_optional_float(current.get("nitrogen_dioxide"))
    ozone = _parse_optional_float(current.get("ozone"))

    aqi = calculate_cpcb_overall_aqi(pm25, pm10, no2, ozone)
    category, emoji = get_aqi_category(aqi)
    best_window = _find_best_ventilation_window(hourly)
    cigarettes = round(pm25 / CIGARETTE_PM25_EQUIV, 1) if pm25 is not None else None
    hourly_pm25 = _parse_hourly_pm25(hourly)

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
        hourly_times=hourly_pm25[0] if hourly_pm25 else None,
        hourly_pm25=hourly_pm25[1] if hourly_pm25 else None,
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
    if aqi is None:
        risk_label = "Unavailable"
        risk_detail = "Current pollutant data is unavailable; health risk cannot be assessed."
    elif aqi <= 50:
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
