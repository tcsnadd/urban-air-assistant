"""
app.py — Urban Air Quality Assistant  |  Streamlit front-end.

Accessibility notes
-------------------
- Color is never the sole indicator of status — every badge includes a text label.
- All form controls have explicit labels.
- Metric cards include aria-friendly alt text via markdown headings.
- High-contrast color palette (WCAG AA compliant backgrounds with dark text).
"""

from __future__ import annotations

import json
import re
from datetime import datetime

import pandas as pd
import streamlit as st

from urban_air_assistant.ai_advisor import (
    COMMUTE_MODES,
    SENSITIVITY_OPTIONS,
    SUPPORTED_LANGUAGES,
    get_ai_advice,
)
from urban_air_assistant.air_quality import (
    AirQualitySnapshot,
    ImpactMetrics,
    calculate_impact_metrics,
    fetch_city_air_quality,
    prepare_hourly_pm25_chart_data,
    sanitize_city_name,
)
from urban_air_assistant.saved_places import (
    MAX_SAVED_PLACES,
    PLACE_LABELS,
    SavedPlace,
    parse_saved_places,
    remove_place,
    save_place,
)
from urban_air_assistant.saved_places_store import register_saved_places_store
from urban_air_assistant.tour_overlay import register_tour_overlay
from urban_air_assistant.tour_state import (
    close_tour_state,
    next_tour_step,
    open_tour_state,
    prev_tour_step,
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

_TOUR_OVERLAY = register_tour_overlay()
_SAVED_PLACES_STORE = register_saved_places_store()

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
    .aqi-good        { background: #2f855a; color: #ffffff; }
    .aqi-satisfactory{ background: #d69e2e; color: #1a202c; }
    .aqi-moderate    { background: #dd6b20; color: #ffffff; }
    .aqi-poor        { background: #c53030; color: #ffffff; }
    .aqi-verypoor    { background: #702459; color: #ffffff; }
    .aqi-severe      { background: #1a202c; color: #ffffff; }
    .aqi-unavailable { background: #4a5568; color: #ffffff; }

    /* High-visibility download buttons */
    div[data-testid="stDownloadButton"] > button {
        background-color: #1b4332;
        color: #ffffff;
        border: 1px solid #143326;
        border-radius: 8px;
        padding: 0.65rem 1.15rem;
        min-height: 2.85rem;
        font-size: 0.96rem;
        font-weight: 700;
        transition: background-color 0.15s ease, transform 0.1s ease;
    }
    div[data-testid="stDownloadButton"] > button:hover {
        background-color: #2d6a4f;
        color: #ffffff;
        border-color: #1b4332;
    }
    div[data-testid="stDownloadButton"] > button:active {
        transform: translateY(1px);
    }

    /* Section divider */
    hr { border: 1px solid #e2e8f0; margin: 24px 0; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Session state defaults & quick presets
# ---------------------------------------------------------------------------

_PRESETS: dict[str, dict[str, object]] = {
    "delhi_severe": {
        "city_input": "Delhi",
        "sensitivity": SENSITIVITY_OPTIONS[0],
        "has_purifier": False,
        "commute_mode": "Car (Petrol)" if "Car (Petrol)" in COMMUTE_MODES else COMMUTE_MODES[0],
        "commute_km": 15.0,
        "language": SUPPORTED_LANGUAGES[0],
    },
    "bengaluru_clean": {
        "city_input": "Bengaluru",
        "sensitivity": "Asthma" if "Asthma" in SENSITIVITY_OPTIONS else SENSITIVITY_OPTIONS[0],
        "has_purifier": True,
        "commute_mode": "Metro/Train" if "Metro/Train" in COMMUTE_MODES else COMMUTE_MODES[0],
        "commute_km": 17.5,
        "language": SUPPORTED_LANGUAGES[0],
    },
    "mumbai_moderate": {
        "city_input": "Mumbai",
        "sensitivity": SENSITIVITY_OPTIONS[0],
        "has_purifier": False,
        "commute_mode": "Bus" if "Bus" in COMMUTE_MODES else COMMUTE_MODES[0],
        "commute_km": 12.0,
        "language": "Hindi" if "Hindi" in SUPPORTED_LANGUAGES else SUPPORTED_LANGUAGES[0],
    },
}

_TOUR_STEPS = (
    (
        "Choose a city and household profile",
        "Enter a city in the sidebar or choose a quick profile. Your location and household "
        "choices shape the air-quality advice and commute comparison.",
    ),
    (
        "Review pollutants and the hourly trend",
        "See PM2.5, PM10, NO₂, ozone, and the 24-hour PM2.5 trend. The chart expands while "
        "this step is active.",
    ),
    (
        "Compare commute emissions",
        "Compare estimated monthly CO₂ across transport modes using your selected one-way distance. "
        "The comparison opens while this step is active.",
    ),
    (
        "Review your plan and export it",
        "Your household-specific plan appears here, with Markdown and plain-text downloads below. "
        "Offline guidance is available if Gemini cannot be reached.",
    ),
)

_TOUR_TARGET_KEYS = {
    "location": (
        "city_input",
        "preset_delhi",
        "preset_bengaluru",
        "preset_mumbai",
    ),
    "air_quality": ("tour_target_pollutants", "tour_target_hourly_chart"),
    "air_quality_placeholder": ("tour_placeholder_air_quality",),
    "commute": ("tour_target_commute",),
    "commute_placeholder": ("tour_placeholder_commute",),
    "plan": ("tour_target_plan", "download_plan_md", "download_plan_txt"),
    "plan_placeholder": ("tour_placeholder_plan",),
}


def _init_session_state() -> None:
    defaults: dict[str, object] = {
        "city_input": "Delhi",
        "sensitivity": SENSITIVITY_OPTIONS[0],
        "has_purifier": False,
        "commute_mode": COMMUTE_MODES[0],
        "commute_km": 10.0,
        "language": SUPPORTED_LANGUAGES[0],
        "has_analyzed": False,
        "show_tour": False,
        "tour_step": 0,
        "saved_places": [],
        "saved_places_loaded": False,
        "saved_places_storage_error": "",
        "saved_places_message": "",
        "saved_places_message_kind": "info",
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _apply_preset(preset_key: str) -> None:
    preset = _PRESETS.get(preset_key)
    if not preset:
        return
    for key, val in preset.items():
        st.session_state[key] = val
    st.session_state["has_analyzed"] = True


def _open_tour() -> None:
    st.session_state["show_tour"], st.session_state["tour_step"] = open_tour_state()


def _close_tour() -> None:
    st.session_state["show_tour"], st.session_state["tour_step"] = close_tour_state()


def _sync_saved_places() -> None:
    places = st.session_state["saved_places"]
    result = _SAVED_PLACES_STORE(
        key="saved_places_storage",
        data={
            "placesJson": json.dumps(places, ensure_ascii=False, separators=(",", ":")),
        },
        width="stretch",
        height=0,
        on_saved_places_json_change=lambda: None,
        on_storage_error_change=lambda: None,
    )

    storage_error = result.storage_error
    if storage_error is not None:
        st.session_state["saved_places_storage_error"] = str(storage_error)

    if st.session_state["saved_places_loaded"]:
        return

    raw_places = result.saved_places_json
    if raw_places is not None:
        try:
            places = parse_saved_places(raw_places)
        except ValueError as exc:
            places = []
            st.session_state["saved_places_storage_error"] = str(exc)
        st.session_state["saved_places"] = places
        st.session_state["saved_places_loaded"] = True
        if places and not st.session_state["has_analyzed"]:
            home_place = next(
                (place for place in places if place["label"] == "Home"),
                places[0],
            )
            st.session_state["city_input"] = home_place["city"]
    elif storage_error:
        st.session_state["saved_places_loaded"] = True


def _select_saved_place(city: str) -> None:
    st.session_state["city_input"] = city
    st.session_state["has_analyzed"] = True
    st.session_state["saved_places_message"] = ""
    st.session_state["saved_places_message_kind"] = "info"


def _save_current_place(city: str, label: str) -> None:
    try:
        st.session_state["saved_places"] = save_place(
            st.session_state["saved_places"],
            city,
            label,
        )
    except ValueError as exc:
        st.session_state["saved_places_message"] = str(exc)
        st.session_state["saved_places_message_kind"] = "error"
        return
    st.session_state["saved_places_message"] = f"Saved {city} as {label} on this device."
    st.session_state["saved_places_message_kind"] = "success"


def _remove_saved_place(city: str) -> None:
    st.session_state["saved_places"] = remove_place(st.session_state["saved_places"], city)
    st.session_state["saved_places_message"] = f"Removed {city} from saved places."
    st.session_state["saved_places_message_kind"] = "info"


def _render_saved_places() -> None:
    if not st.session_state["saved_places_loaded"]:
        return

    storage_error = st.session_state["saved_places_storage_error"]
    if storage_error:
        st.warning(
            f"{storage_error} Saved places are only available for this browser and device.",
            icon="⚠️",
        )

    message = st.session_state["saved_places_message"]
    if message:
        message_kind = st.session_state["saved_places_message_kind"]
        if message_kind == "success":
            st.success(message)
        elif message_kind == "error":
            st.error(message)
        else:
            st.info(message)

    places: list[SavedPlace] = st.session_state["saved_places"]
    if not places:
        return

    st.markdown("#### 📍 Your places")
    st.caption("Saved on this device. Choose a place to fetch results using your current profile.")
    for index, place in enumerate(places):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button(
                f"{place['label']} · {place['city']}",
                key=f"select_saved_place_{index}",
                on_click=_select_saved_place,
                args=(place["city"],),
                width="content",
            )
            st.button(
                "Remove",
                key=f"remove_saved_place_{index}",
                on_click=_remove_saved_place,
                args=(place["city"],),
                width="content",
            )


def _render_save_place_prompt(city: str) -> None:
    places: list[SavedPlace] = st.session_state["saved_places"]
    existing = next(
        (place for place in places if place["city"].casefold() == city.casefold()),
        None,
    )
    popover_label = f"☆ Save {city}" if existing is None else f"✎ Saved as {existing['label']}"
    with st.popover(popover_label, width="content"):
        st.caption("Keep this place handy on this device. No account or GPS is used.")
        label = st.selectbox(
            "Save as",
            options=PLACE_LABELS,
            index=PLACE_LABELS.index(existing["label"]) if existing else 0,
            key="saved_place_label",
        )
        at_capacity = len(places) >= MAX_SAVED_PLACES and existing is None
        if at_capacity:
            st.caption(f"Remove a place before saving another (limit: {MAX_SAVED_PLACES}).")
        st.button(
            "Save place",
            key="save_current_place",
            on_click=_save_current_place,
            args=(city, label),
            disabled=at_capacity,
            type="primary",
            width="stretch",
        )


def _render_tour_placeholder(step: int) -> None:
    placeholders = {
        1: (
            "tour_placeholder_air_quality",
            "## 📊 Pollutant metrics and 24-hour trend",
            "Analyse your profile to load real pollutant readings and hourly PM2.5 data here.",
        ),
        2: (
            "tour_placeholder_commute",
            "## 🚆 Commute CO₂ comparison",
            "Analyse your profile to compare estimated monthly emissions across commute modes.",
        ),
        3: (
            "tour_placeholder_plan",
            "## 🤖 Personalised plan and reports",
            "Analyse your profile to generate household-specific guidance and report downloads.",
        ),
    }
    key, heading, description = placeholders[step]
    with st.container(key=key):
        st.markdown(heading)
        st.caption(description)


def _render_tour_overlay(has_analyzed: bool) -> None:
    step = min(max(int(st.session_state["tour_step"]), 0), len(_TOUR_STEPS) - 1)
    if step == 0:
        target_keys = _TOUR_TARGET_KEYS["location"]
    elif step == 1:
        target_keys = _TOUR_TARGET_KEYS[
            "air_quality" if has_analyzed else "air_quality_placeholder"
        ]
    elif step == 2:
        target_keys = _TOUR_TARGET_KEYS["commute" if has_analyzed else "commute_placeholder"]
    else:
        target_keys = _TOUR_TARGET_KEYS["plan" if has_analyzed else "plan_placeholder"]

    title, description = _TOUR_STEPS[step]
    result = _TOUR_OVERLAY(
        key="tour_overlay",
        data={
            "open": bool(st.session_state["show_tour"]),
            "step": step,
            "totalSteps": len(_TOUR_STEPS),
            "title": title,
            "description": description,
            "targetSelectors": [f".st-key-{key}" for key in target_keys],
        },
        width="stretch",
        height=0,
        on_action_change=lambda: None,
    )

    action = result.action
    if action == "next":
        if step == len(_TOUR_STEPS) - 1:
            _close_tour()
        else:
            st.session_state["tour_step"] = next_tour_step(step, len(_TOUR_STEPS))
    elif action == "back":
        st.session_state["tour_step"] = prev_tour_step(step, len(_TOUR_STEPS))
    elif action in {"skip", "close"}:
        _close_tour()
    else:
        return
    st.rerun()


_init_session_state()
_sync_saved_places()

# ---------------------------------------------------------------------------
# Cached API call & report helpers
# ---------------------------------------------------------------------------


@st.cache_data(ttl=600)
def cached_fetch_air_quality(city: str) -> AirQualitySnapshot:
    """Cached wrapper — refreshes every 10 minutes."""
    return fetch_city_air_quality(city)


@st.cache_data(ttl=600)
def cached_get_ai_advice(
    snapshot: AirQualitySnapshot,
    metrics: ImpactMetrics,
    city: str,
    sensitivity: str,
    has_purifier: bool,
    commute_mode: str,
    commute_km: float,
    language: str,
) -> str:
    """Cache personalised Gemini plans for 10 minutes."""
    return get_ai_advice(
        snapshot=snapshot,
        metrics=metrics,
        city=city,
        sensitivity=sensitivity,
        has_purifier=has_purifier,
        commute_mode=commute_mode,
        commute_km=commute_km,
        language=language,
    )


def _build_commute_comparison(
    snapshot: AirQualitySnapshot,
    has_purifier: bool,
    commute_km: float,
) -> pd.DataFrame:
    """Build a compact monthly CO2 comparison table across available commute modes."""
    rows: list[dict[str, object]] = []
    for mode in COMMUTE_MODES:
        mode_metrics = calculate_impact_metrics(snapshot, has_purifier, mode, commute_km)
        rows.append(
            {
                "Commute Mode": mode,
                "Daily CO₂ (kg)": round(mode_metrics.daily_co2_kg, 2),
                "Monthly CO₂ (kg)": round(mode_metrics.monthly_co2_kg, 1),
                "Monthly Saved (kg/mo)": round(mode_metrics.co2_saved_monthly_kg, 1),
            }
        )
    return pd.DataFrame(rows)


def _slugify_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip().lower()).strip("_")
    return cleaned or "air_quality"


def _build_report_markdown(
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
    """Format a clean downloadable Markdown report."""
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


def _build_report_text(markdown_report: str) -> str:
    """Convert Markdown report into plain text for .txt download."""
    plain = re.sub(r"^#+\s*", "", markdown_report, flags=re.MULTILINE)
    plain = plain.replace("**", "").replace("*", "")
    return plain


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
    "Unavailable": "aqi-unavailable",
}


def _aqi_badge(category: str, aqi: int | None, emoji: str) -> str:
    css_class = _AQI_CLASS_MAP.get(category, "aqi-unavailable")
    aqi_label = f"AQI {aqi}" if aqi is not None else "AQI unavailable"
    return (
        f'<span class="aqi-badge {css_class}" role="status" '
        f'aria-label="{aqi_label} — {category}">'
        f"{emoji} {category} ({aqi_label})</span>"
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
        key="city_input",
        max_chars=60,
        help="Enter an Indian city name (max 60 characters).",
        placeholder="e.g. Mumbai, Hyderabad, Bengaluru",
    )

    st.markdown("### 👨‍👩‍👧 Household Profile")
    sensitivity = st.selectbox(
        "Household sensitivity",
        options=list(SENSITIVITY_OPTIONS),
        key="sensitivity",
        help="Select the most sensitive group in your household.",
    )
    has_purifier = st.toggle(
        "Air purifier installed",
        key="has_purifier",
        help="HEPA purifier typically reduces indoor PM2.5 by ~80%.",
    )

    st.markdown("### 🚗 Daily Commute")
    commute_mode = st.selectbox(
        "Commute mode",
        options=list(COMMUTE_MODES),
        key="commute_mode",
    )
    commute_km = st.number_input(
        "One-way distance (km)",
        min_value=0.0,
        max_value=500.0,
        key="commute_km",
        step=0.5,
        help="One-way commute distance in kilometres.",
    )

    st.markdown("### 🌐 Language")
    language = st.selectbox(
        "Response language",
        options=list(SUPPORTED_LANGUAGES),
        key="language",
    )

    submitted = st.form_submit_button(
        "🔍 Analyse Air Quality",
        key="submit_profile",
        width="stretch",
        type="primary",
    )

if submitted:
    st.session_state["has_analyzed"] = True

# ---------------------------------------------------------------------------
# Main content area
# ---------------------------------------------------------------------------

st.title("🌿 Urban Air Quality Assistant")
st.markdown(
    "Real-time CPCB AQI, personalised health impact metrics, "
    "and an AI-generated sustainability plan — tailored to your household."
)

st.button(
    "Take a quick tour",
    key="open_tour_button",
    icon=":material/tour:",
    on_click=_open_tour,
    width="content",
)
_render_saved_places()

tour_open = bool(st.session_state["show_tour"])
tour_step = int(st.session_state["tour_step"])
_render_tour_overlay(bool(st.session_state["has_analyzed"]))

# Quick scenario presets for fast exploration / demoing
st.caption("⚡ Quick sample profiles:")
p_col1, p_col2, p_col3 = st.columns(3)
with p_col1:
    st.button(
        "🚨 Delhi · Petrol Car (15 km)",
        key="preset_delhi",
        width="stretch",
        on_click=_apply_preset,
        args=("delhi_severe",),
    )
with p_col2:
    st.button(
        "🌿 Bengaluru · Asthma + Purifier",
        key="preset_bengaluru",
        width="stretch",
        on_click=_apply_preset,
        args=("bengaluru_clean",),
    )
with p_col3:
    st.button(
        "🇮🇳 Mumbai · Bus (Hindi)",
        key="preset_mumbai",
        width="stretch",
        on_click=_apply_preset,
        args=("mumbai_moderate",),
    )

if not st.session_state["has_analyzed"]:
    st.info(
        "👈 Fill in your household profile in the sidebar and click "
        "**Analyse Air Quality** — or pick a quick sample profile above to get started.",
        icon="ℹ️",
    )
    if tour_open:
        for placeholder_step in (1, 2, 3):
            _render_tour_placeholder(placeholder_step)
    st.stop()

active_city_input = str(st.session_state["city_input"])
active_sensitivity = str(st.session_state["sensitivity"])
active_has_purifier = bool(st.session_state["has_purifier"])
active_commute_mode = str(st.session_state["commute_mode"])
active_commute_km = float(st.session_state["commute_km"])
active_language = str(st.session_state["language"])

# --- Validate city input ---
try:
    city = sanitize_city_name(active_city_input)
except ValueError as exc:
    st.error(f"**Invalid city name:** {exc}", icon="🚫")
    st.stop()

# --- Fetch data ---
with st.spinner(f"Fetching live air quality data for **{city}**…"):
    try:
        snapshot = cached_fetch_air_quality(city)
    except ValueError as exc:
        st.error(
            f"**City not found:** {exc}\n\nPlease check the spelling or try a nearby major city.",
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

metrics = calculate_impact_metrics(
    snapshot,
    active_has_purifier,
    active_commute_mode,
    active_commute_km,
)

# ---------------------------------------------------------------------------
# Section 1 — Live AQI Overview
# ---------------------------------------------------------------------------

st.markdown("## 📊 Live Air Quality — " + city)
_render_save_place_prompt(city)
st.markdown(
    _aqi_badge(snapshot.aqi_category, snapshot.aqi, snapshot.aqi_emoji),
    unsafe_allow_html=True,
)

with st.container(key="tour_target_pollutants"):
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        pm25_display = f"{snapshot.pm25:.1f}" if snapshot.pm25 is not None else "Unavailable"
        st.markdown(
            f'<div class="metric-card"><h4>PM2.5 (µg/m³)</h4><p>{pm25_display}</p></div>',
            unsafe_allow_html=True,
        )
    with col2:
        pm10_display = f"{snapshot.pm10:.1f}" if snapshot.pm10 is not None else "Unavailable"
        st.markdown(
            f'<div class="metric-card"><h4>PM10 (µg/m³)</h4><p>{pm10_display}</p></div>',
            unsafe_allow_html=True,
        )
    with col3:
        no2_display = f"{snapshot.no2:.1f}" if snapshot.no2 is not None else "Unavailable"
        st.markdown(
            f'<div class="metric-card"><h4>NO₂ (µg/m³)</h4><p>{no2_display}</p></div>',
            unsafe_allow_html=True,
        )
    with col4:
        ozone_display = f"{snapshot.ozone:.1f}" if snapshot.ozone is not None else "Unavailable"
        st.markdown(
            f'<div class="metric-card"><h4>Ozone (µg/m³)</h4><p>{ozone_display}</p></div>',
            unsafe_allow_html=True,
        )

col_a, col_b = st.columns(2)
with col_a:
    st.info(
        f"🕒 **Lowest-PM2.5 Window:** {snapshot.best_ventilation_window}",
        icon="🌬️",
    )
with col_b:
    cigarettes_display = (
        f"{snapshot.cigarette_equivalent:.1f}"
        if snapshot.cigarette_equivalent is not None
        else "Unavailable"
    )
    st.warning(
        f"🚬 **Cigarette-equivalent exposure:** {cigarettes_display} cigarettes/day",
        icon="⚠️",
    )

# ---------------------------------------------------------------------------
# 24-hour PM2.5 trend
# ---------------------------------------------------------------------------

with (
    st.container(key="tour_target_hourly_chart"),
    st.expander(
        "🕒 24-Hour PM2.5 Trend",
        expanded=tour_open and tour_step == 1,
    ),
):
    chart_data = prepare_hourly_pm25_chart_data(snapshot)
    if chart_data is not None:
        hourly_df = pd.DataFrame(chart_data)
        st.bar_chart(
            hourly_df,
            x="Hour",
            y="PM2.5 (µg/m³)",
            x_label="Hour",
            y_label="PM2.5 (µg/m³)",
            alt="Hourly PM2.5 concentration from 00:00 through 23:00",
        )
        st.caption(
            "Source: Open-Meteo hourly air quality data. "
            "Informational guidance only, not medical advice."
        )
    else:
        st.caption("Hourly PM2.5 data is unavailable for this location.")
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
    f"{risk_color} **Health Risk:** {metrics.health_risk_label} — *{metrics.health_risk_detail}*"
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

if active_has_purifier:
    st.success(
        f"🌀 **Air purifier active** — indoor PM2.5 reduced by ~{metrics.indoor_improvement_pct:.0f}%.",
        icon="✅",
    )
else:
    st.info(
        "💡 A HEPA air purifier could reduce your indoor PM2.5 by ~80%.",
        icon="💡",
    )

with (
    st.container(key="tour_target_commute"),
    st.expander(
        f"🚆 Compare Monthly CO₂ Across Commute Modes ({active_commute_km:.1f} km one-way)",
        expanded=tour_open and tour_step == 2,
    ),
):
    comparison_df = _build_commute_comparison(
        snapshot=snapshot,
        has_purifier=active_has_purifier,
        commute_km=active_commute_km,
    )
    st.dataframe(comparison_df, width="stretch", hide_index=True)
# ---------------------------------------------------------------------------
# Section 3 — AI-Generated Plan & Export
# ---------------------------------------------------------------------------

st.markdown("---")
with st.container(key="tour_target_plan"):
    st.markdown("## 🤖 Your Personalised Sustainability Plan")
    st.caption(
        f"Generated for: **{city}** | Sensitivity: **{active_sensitivity}** | "
        f"Language: **{active_language}** | Commute: **{active_commute_mode}** ({active_commute_km:.0f} km)"
    )

if snapshot.aqi is None:
    st.warning(
        "Current pollutant data is unavailable. Check current outdoor conditions before "
        "deciding whether to open windows or exercise outside.",
        title="AQI unavailable",
    )
elif snapshot.aqi > 100:
    st.warning(
        "This is only the lowest forecast PM2.5 period, not a safe-ventilation window. "
        "Keep windows closed while outdoor air is polluted and avoid outdoor exertion.",
        title="Outdoor air remains polluted",
    )

with st.spinner("Generating your personalised plan with Gemini AI…"):
    advice = cached_get_ai_advice(
        snapshot=snapshot,
        metrics=metrics,
        city=city,
        sensitivity=active_sensitivity,
        has_purifier=active_has_purifier,
        commute_mode=active_commute_mode,
        commute_km=active_commute_km,
        language=active_language,
    )

st.markdown(advice)

st.markdown("#### 💾 Export Your Action Plan")
slug_city = _slugify_filename(city)
report_md = _build_report_markdown(
    city=city,
    snapshot=snapshot,
    metrics=metrics,
    sensitivity=active_sensitivity,
    has_purifier=active_has_purifier,
    commute_mode=active_commute_mode,
    commute_km=active_commute_km,
    language=active_language,
    advice=advice,
)
report_txt = _build_report_text(report_md)

dl_col1, dl_col2, _ = st.columns([1.35, 1.35, 2.3])
with dl_col1:
    st.download_button(
        label="⬇️ Download Plan (.md)",
        key="download_plan_md",
        data=report_md,
        file_name=f"{slug_city}_air_quality_plan.md",
        mime="text/markdown",
        width="stretch",
        help="Download the full metrics and AI sustainability plan as Markdown.",
    )
with dl_col2:
    st.download_button(
        label="📄 Download Report (.txt)",
        key="download_plan_txt",
        data=report_txt,
        file_name=f"{slug_city}_air_quality_plan.txt",
        mime="text/plain",
        width="stretch",
        help="Download a plain-text version of your plan.",
    )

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
