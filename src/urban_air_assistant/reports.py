"""Report formatting helpers for downloadable air-quality plans."""

from __future__ import annotations

import re
from datetime import datetime

from urban_air_assistant.air_quality import AirQualitySnapshot, ImpactMetrics


def slugify_filename(name: str) -> str:
    """Convert a city name into a safe, readable filename fragment."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip().lower()).strip("_")
    return cleaned or "air_quality"


def build_report_markdown(
    city: str,
    snapshot: AirQualitySnapshot,
    metrics: ImpactMetrics,
    sensitivity: str,
    has_purifier: bool,
    commute_mode: str,
    commute_km: float,
    language: str,
    advice: str,
) -> str:
    """Format the current air-quality metrics and plan as Markdown."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    purifier_status = "Yes (~80% indoor PM2.5 reduction)" if has_purifier else "No"
    pm25 = f"{snapshot.pm25:.1f}" if snapshot.pm25 is not None else "Unavailable"
    pm10 = f"{snapshot.pm10:.1f}" if snapshot.pm10 is not None else "Unavailable"
    no2 = f"{snapshot.no2:.1f}" if snapshot.no2 is not None else "Unavailable"
    ozone = f"{snapshot.ozone:.1f}" if snapshot.ozone is not None else "Unavailable"
    cigarettes = (
        f"{snapshot.cigarette_equivalent:.1f}"
        if snapshot.cigarette_equivalent is not None
        else "Unavailable"
    )

    aqi_display = str(snapshot.aqi) if snapshot.aqi is not None else "Unavailable"
    return (
        f"# Urban Air Quality Action Plan — {city}\n\n"
        f"- **Generated:** {timestamp}\n"
        f"- **CPCB AQI:** {aqi_display} ({snapshot.aqi_category})\n"
        f"- **Pollutants:** PM2.5 {pm25} µg/m³ | "
        f"PM10 {pm10} µg/m³ | "
        f"NO₂ {no2} µg/m³ | "
        f"Ozone {ozone} µg/m³\n"
        f"- **Lowest-PM2.5 Window:** {snapshot.best_ventilation_window}\n"
        f"- **Cigarette-Equivalent Exposure:** {cigarettes} cigarettes/day\n"
        f"- **Health Risk:** {metrics.health_risk_label} — {metrics.health_risk_detail}\n"
        f"- **Commute:** {commute_mode} ({commute_km:.1f} km one-way) | "
        f"Daily CO₂: {metrics.daily_co2_kg:.2f} kg | "
        f"Monthly CO₂: {metrics.monthly_co2_kg:.1f} kg | "
        f"Monthly Saved: {metrics.co2_saved_monthly_kg:.1f} kg/mo\n"
        f"- **Household Sensitivity:** {sensitivity} | **Purifier Installed:** {purifier_status}\n"
        f"- **Language:** {language}\n\n"
        f"## Personalised Sustainability Plan\n\n"
        f"{advice}\n\n"
        f"---\n"
        f"*Data source: Open-Meteo Air Quality API · Scale: CPCB India · "
        f"Informational guidance only (not medical advice).*\n"
    )


def build_report_text(markdown_report: str) -> str:
    """Convert a Markdown report into plain text."""
    plain = re.sub(r"^#+\s*", "", markdown_report, flags=re.MULTILINE)
    return plain.replace("**", "").replace("*", "")
