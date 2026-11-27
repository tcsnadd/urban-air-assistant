"""
app.py — Urban Air Quality Assistant  |  Streamlit front-end.

Accessibility notes
-------------------
* Color is never the sole indicator of status — every badge includes a text label.
* All form controls have explicit labels.
* Metric cards include aria-friendly alt text via markdown headings.
* High-contrast color palette (WCAG AA compliant backgrounds with dark text).
"""

from __future__ import annotations

import streamlit as st

from urban_air_assistant.ai_advisor import (
    COMMUTE_MODES,
    SENSITIVITY_OPTIONS,
    SUPPORTED_LANGUAGES,
    get_ai_advice,
)
from urban_air_assistant.air_quality import (
    AirQualitySnapshot,
    calculate_impact_metrics,
    fetch_city_air_quality,
    sanitize_city_name,
)

# ---------------------------------------------------------------------------
# Page config — must be first Streamlit call
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Urban Air Quality Assistant",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Custom CSS — high-contrast, accessible
# ---------------------------------------------------------------------------

st.markdown(
    """
    <style>
    /* Metric card */
    .metric-card {
        background: #f0f4f8;
        border-radius: 10px;
        padding: 16px 20px;
        margin-bottom: 8px;
        border-left: 5px solid #2d6a4f;
    }
    .metric-card h4 { margin: 0 0 4px 0; color: #1b4332; font-size: 0.85rem; }
    .metric-card p  { margin: 0; font-size: 1.4rem; font-weight: 700; color: #1b2e1f; }

    /* AQI badge — color + text, never color-only */
    .aqi-badge {
        display: inline-block;
        padding: 6px 16px;
        border-radius: 20px;
        font-weight: 700;
        font-size: 1rem;
        color: #fff;
        margin-bottom: 12px;
    }
    .aqi-good        { background: #38a169; }
    .aqi-satisfactory{ background: #d69e2e; color: #1a1a1a; }
    .aqi-moderate    { background: #dd6b20; }
    .aqi-poor        { background: #c53030; }
    .aqi-verypoor    { background: #702459; }
    .aqi-severe      { background: #1a202c; }

    /* Section divider */
    hr { border: 1px solid #e2e8f0; margin: 24px 0; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Cached API call
# ---------------------------------------------------------------------------


@st.cache_data(ttl=600)
def cached_fetch_air_quality(city: str) -> AirQualitySnapshot:
    """Cached wrapper — refreshes every 10 minutes."""
    return fetch_city_air_quality(city)


# ---------------------------------------------------------------------------
# Helper: AQI badge HTML
# ---------------------------------------------------------------------------

_AQI_CLASS_MAP = {
    "Good": "aqi-good",
    "Satisfactory": "aqi-satisfactory",
    "Moderate": "aqi-moderate",
    "Poor": "aqi-poor",
    "Very Poor": "aqi-verypoor",
    "Severe": "aqi-severe",
}


def _aqi_badge(category: str, aqi: int, emoji: str) -> str:
    css_class = _AQI_CLASS_MAP.get(category, "aqi-severe")
    return (
        f'<span class="aqi-badge {css_class}" role="status" '
        f'aria-label="AQI {aqi} — {category}">'
        f"{emoji} {category} (AQI {aqi})</span>"
    )


# ---------------------------------------------------------------------------
# Sidebar — household profile form
# ---------------------------------------------------------------------------

st.sidebar.image(
    "https://img.icons8.com/color/96/air-quality.png",
    width=64,
)
st.sidebar.title("🌿 Urban Air Assistant")
st.sidebar.caption("PromptWars Virtual Challenge 06")
st.sidebar.markdown("---")

with st.sidebar.form("profile_form", clear_on_submit=False):
    st.markdown("### 📍 Location")
    city_input = st.text_input(
        "City name",
        value="Delhi",
        max_chars=60,
        help="Enter an Indian city name (max 60 characters).",
        placeholder="e.g. Mumbai, Hyderabad, Bengaluru",
    )

    st.markdown("### 👨‍👩‍👧 Household Profile")
    sensitivity = st.selectbox(
        "Household sensitivity",
        options=list(SENSITIVITY_OPTIONS),
        index=0,
        help="Select the most sensitive group in your household.",
    )
    has_purifier = st.toggle(
        "Air purifier installed",
        value=False,
        help="HEPA purifier typically reduces indoor PM2.5 by ~80%.",
    )

    st.markdown("### 🚗 Daily Commute")
    commute_mode = st.selectbox(
        "Commute mode",
        options=list(COMMUTE_MODES),
        index=0,
    )
    commute_km = st.number_input(
        "One-way distance (km)",
        min_value=0.0,
        max_value=500.0,
        value=10.0,
        step=0.5,
        help="One-way commute distance in kilometres.",
    )

    st.markdown("### 🌐 Language")
    language = st.selectbox(
        "Response language",
        options=list(SUPPORTED_LANGUAGES),
        index=0,
    )

    submitted = st.form_submit_button(
        "🔍 Analyse Air Quality",
        use_container_width=True,
        type="primary",
    )

# ---------------------------------------------------------------------------
# Main content area
# ---------------------------------------------------------------------------

st.title("🌿 Urban Air Quality Assistant")
st.markdown(
    "Real-time CPCB AQI, personalised health impact metrics, "
    "and an AI-generated sustainability plan — tailored to your household."
)

if not submitted:
    st.info(
        "👈 Fill in your household profile in the sidebar and click "
        "**Analyse Air Quality** to get started.",
        icon="ℹ️",
    )
    st.stop()

# --- Validate city input ---
try:
    city = sanitize_city_name(city_input)
except ValueError as exc:
    st.error(f"**Invalid city name:** {exc}", icon="🚫")
    st.stop()

# --- Fetch data ---
with st.spinner(f"Fetching live air quality data for **{city}**…"):
    try:
        snapshot = cached_fetch_air_quality(city)
    except ValueError as exc:
        st.error(
            f"**City not found:** {exc}\n\n"
            "Please check the spelling or try a nearby major city.",
            icon="🗺️",
        )
        st.stop()
    except Exception as exc:  # noqa: BLE001
        st.error(
            f"**Network error:** Could not reach the air quality API.\n\n"
            f"Details: `{type(exc).__name__}: {exc}`\n\n"
            "Please check your internet connection and try again.",
            icon="🌐",
        )
        st.stop()

metrics = calculate_impact_metrics(snapshot, has_purifier, commute_mode, commute_km)

# ---------------------------------------------------------------------------
# Section 1 — Live AQI Overview
# ---------------------------------------------------------------------------

st.markdown("## 📊 Live Air Quality — " + city)
st.markdown(
    _aqi_badge(snapshot.aqi_category, snapshot.aqi, snapshot.aqi_emoji),
    unsafe_allow_html=True,
)

col1, col2, col3, col4 = st.columns(4)

with col1:
    st.markdown(
        f'<div class="metric-card"><h4>PM2.5 (µg/m³)</h4>'
        f"<p>{snapshot.pm25:.1f}</p></div>",
        unsafe_allow_html=True,
    )
with col2:
    st.markdown(
        f'<div class="metric-card"><h4>PM10 (µg/m³)</h4>'
        f"<p>{snapshot.pm10:.1f}</p></div>",
        unsafe_allow_html=True,
    )
with col3:
    st.markdown(
        f'<div class="metric-card"><h4>NO₂ (µg/m³)</h4>'
        f"<p>{snapshot.no2:.1f}</p></div>",
        unsafe_allow_html=True,
    )
with col4:
    st.markdown(
        f'<div class="metric-card"><h4>Ozone (µg/m³)</h4>'
        f"<p>{snapshot.ozone:.1f}</p></div>",
        unsafe_allow_html=True,
    )

col_a, col_b = st.columns(2)
with col_a:
    st.info(
        f"🪟 **Best Ventilation Window:** {snapshot.best_ventilation_window}",
        icon="🌬️",
    )
with col_b:
    st.warning(
        f"🚬 **Cigarette-equivalent exposure:** {snapshot.cigarette_equivalent:.1f} cigarettes/day",
        icon="⚠️",
    )

# ---------------------------------------------------------------------------
# Section 2 — Impact Metrics
# ---------------------------------------------------------------------------

st.markdown("---")
st.markdown("## 🌱 Your Daily Impact Metrics")

risk_color = {
    "Low": "✅",
    "Low–Moderate": "🟡",
    "Moderate": "🟠",
    "High": "🔴",
    "Very High": "🟣",
    "Hazardous": "⛔",
}.get(metrics.health_risk_label, "⚠️")

st.markdown(
    f"{risk_color} **Health Risk:** {metrics.health_risk_label} — "
    f"*{metrics.health_risk_detail}*"
)

col5, col6, col7 = st.columns(3)
with col5:
    st.markdown(
        f'<div class="metric-card"><h4>Daily CO₂ (commute)</h4>'
        f"<p>{metrics.daily_co2_kg:.2f} kg</p></div>",
        unsafe_allow_html=True,
    )
with col6:
    st.markdown(
        f'<div class="metric-card"><h4>Monthly CO₂ (commute)</h4>'
        f"<p>{metrics.monthly_co2_kg:.1f} kg</p></div>",
        unsafe_allow_html=True,
    )
with col7:
    st.markdown(
        f'<div class="metric-card"><h4>CO₂ Saved (→ Metro)</h4>'
        f"<p>{metrics.co2_saved_monthly_kg:.1f} kg/mo</p></div>",
        unsafe_allow_html=True,
    )

if has_purifier:
    st.success(
        f"🌀 **Air purifier active** — indoor PM2.5 reduced by ~{metrics.indoor_improvement_pct:.0f}%.",
        icon="✅",
    )
else:
    st.info(
        "💡 A HEPA air purifier could reduce your indoor PM2.5 by ~80%.",
        icon="💡",
    )

# ---------------------------------------------------------------------------
# Section 3 — AI-Generated Plan
# ---------------------------------------------------------------------------

st.markdown("---")
st.markdown("## 🤖 Your Personalised Sustainability Plan")
st.caption(
    f"Generated for: **{city}** | Sensitivity: **{sensitivity}** | "
    f"Language: **{language}** | Commute: **{commute_mode}** ({commute_km:.0f} km)"
)

with st.spinner("Generating your personalised plan with Gemini AI…"):
    advice = get_ai_advice(
        snapshot=snapshot,
        metrics=metrics,
        city=city,
        sensitivity=sensitivity,
        has_purifier=has_purifier,
        commute_mode=commute_mode,
        commute_km=commute_km,
        language=language,
    )

st.markdown(advice)

# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------

st.markdown("---")
st.caption(
    "Data: [Open-Meteo Air Quality API](https://open-meteo.com/) (free, no key) · "
    "AQI: [CPCB India standard](https://cpcb.nic.in/) · "
    "AI: Google Gemini · "
    "Built for PromptWars Virtual Challenge 06"
)
