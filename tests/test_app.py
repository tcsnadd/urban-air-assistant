"""Unit and Streamlit interaction tests for the air-quality assistant."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.errors import StreamlitSecretNotFoundError
from streamlit.testing.v1 import AppTest

import urban_air_assistant.ai_advisor as ai_advisor_module
import urban_air_assistant.air_quality as air_quality_module
from urban_air_assistant.ai_advisor import (
    _append_safety_notice,
    _build_fallback,
    _build_prompt,
    _sanitize_enum,
    _sanitize_short_text,
    get_ai_advice,
)
from urban_air_assistant.air_quality import (
    AirQualitySnapshot,
    ImpactMetrics,
    _find_best_ventilation_window,
    _geocode_city,
    _parse_hourly_pm25,
    calculate_cpcb_overall_aqi,
    calculate_cpcb_pm25_aqi,
    calculate_impact_metrics,
    fetch_city_air_quality,
    get_aqi_category,
    prepare_hourly_pm25_chart_data,
    sanitize_city_name,
)
from urban_air_assistant.reports import (
    build_report_markdown,
    build_report_text,
    slugify_filename,
)
from urban_air_assistant.saved_places import (
    MAX_SAVED_PLACES,
    parse_saved_places,
    remove_place,
    save_place,
)
from urban_air_assistant.tour_state import (
    close_tour_state,
    next_tour_step,
    open_tour_state,
    prev_tour_step,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def sample_snapshot() -> AirQualitySnapshot:
    return AirQualitySnapshot(
        city="Delhi",
        latitude=28.6,
        longitude=77.2,
        aqi=185,
        aqi_category="Moderate",
        aqi_emoji="🟠",
        pm25=72.5,
        pm10=140.0,
        no2=35.0,
        ozone=80.0,
        best_ventilation_window="06:00–08:00",
        cigarette_equivalent=3.3,
    )


@pytest.fixture()
def sample_metrics() -> ImpactMetrics:
    return ImpactMetrics(
        daily_co2_kg=3.84,
        monthly_co2_kg=84.48,
        alternative_co2_kg=18.04,
        co2_saved_monthly_kg=66.44,
        indoor_improvement_pct=0.0,
        health_risk_label="Moderate",
        health_risk_detail="Everyone may experience some effects.",
    )


# ===========================================================================
# 1. calculate_cpcb_pm25_aqi — all CPCB categories and edge cases
# ===========================================================================


class TestCalculateCpcbPm25Aqi:
    """CPCB PM2.5 AQI calculation across all breakpoint segments."""

    # --- Edge cases ---
    def test_zero_concentration(self):
        assert calculate_cpcb_pm25_aqi(0.0) == 0

    def test_negative_concentration(self):
        assert calculate_cpcb_pm25_aqi(-10.0) == 0

    def test_above_max_concentration(self):
        assert calculate_cpcb_pm25_aqi(600.0) == 500

    def test_exactly_500(self):
        assert calculate_cpcb_pm25_aqi(500.0) == 500

    # --- Good (0–50 µg/m³ → AQI 0–50) ---
    def test_good_lower_bound(self):
        assert calculate_cpcb_pm25_aqi(0.1) == 0

    def test_good_midpoint(self):
        # 15 µg/m³ → midpoint of [0,30] → AQI ~25
        result = calculate_cpcb_pm25_aqi(15.0)
        assert 20 <= result <= 30

    def test_good_upper_bound(self):
        assert calculate_cpcb_pm25_aqi(30.0) == 50

    # --- Satisfactory (30.1–60 µg/m³ → AQI 51–100) ---
    def test_satisfactory_lower(self):
        result = calculate_cpcb_pm25_aqi(30.1)
        assert 51 <= result <= 55

    def test_satisfactory_upper(self):
        assert calculate_cpcb_pm25_aqi(60.0) == 100

    # --- Moderate (60.1–90 µg/m³ → AQI 101–200) ---
    def test_moderate_lower(self):
        result = calculate_cpcb_pm25_aqi(60.1)
        assert 101 <= result <= 105

    def test_moderate_midpoint(self):
        result = calculate_cpcb_pm25_aqi(75.0)
        assert 148 <= result <= 152

    def test_moderate_upper(self):
        assert calculate_cpcb_pm25_aqi(90.0) == 200

    # --- Poor (90.1–120 µg/m³ → AQI 201–300) ---
    def test_poor_lower(self):
        result = calculate_cpcb_pm25_aqi(90.1)
        assert 201 <= result <= 205

    def test_poor_upper(self):
        assert calculate_cpcb_pm25_aqi(120.0) == 300

    # --- Very Poor (120.1–250 µg/m³ → AQI 301–400) ---
    def test_very_poor_lower(self):
        result = calculate_cpcb_pm25_aqi(120.1)
        assert 301 <= result <= 305

    def test_very_poor_midpoint(self):
        result = calculate_cpcb_pm25_aqi(185.0)
        assert 348 <= result <= 352

    def test_very_poor_upper(self):
        assert calculate_cpcb_pm25_aqi(250.0) == 400

    # --- Severe (250.1–500 µg/m³ → AQI 401–500) ---
    def test_severe_lower(self):
        result = calculate_cpcb_pm25_aqi(250.1)
        assert 401 <= result <= 405

    def test_severe_midpoint(self):
        result = calculate_cpcb_pm25_aqi(375.0)
        assert 448 <= result <= 452

    def test_severe_upper(self):
        assert calculate_cpcb_pm25_aqi(500.0) == 500

    @pytest.mark.parametrize(
        ("concentration", "expected"),
        [
            (30.05, 51),
            (60.05, 101),
            (90.05, 201),
            (120.05, 301),
            (250.05, 401),
        ],
    )
    def test_boundary_gap_values(self, concentration, expected):
        assert abs(calculate_cpcb_pm25_aqi(concentration) - expected) <= 1


class TestGetAqiCategory:
    def test_good(self):
        label, emoji = get_aqi_category(30)
        assert label == "Good"
        assert emoji == "🟢"

    def test_satisfactory(self):
        label, _ = get_aqi_category(75)
        assert label == "Satisfactory"

    def test_moderate(self):
        label, _ = get_aqi_category(150)
        assert label == "Moderate"

    def test_poor(self):
        label, _ = get_aqi_category(250)
        assert label == "Poor"

    def test_very_poor(self):
        label, _ = get_aqi_category(350)
        assert label == "Very Poor"

    def test_severe(self):
        label, emoji = get_aqi_category(500)
        assert label == "Severe"
        assert emoji == "⛔"

    def test_above_500(self):
        label, emoji = get_aqi_category(999)
        assert label == "Severe"
        assert emoji == "⛔"


class TestTourState:
    def test_next_tour_step_advances_and_clamps(self):
        assert next_tour_step(0, 4) == 1
        assert next_tour_step(3, 4) == 3
        assert next_tour_step(-2, 4) == 0
        assert next_tour_step(8, 4) == 3

    def test_previous_tour_step_goes_back_and_clamps(self):
        assert prev_tour_step(2, 4) == 1
        assert prev_tour_step(0, 4) == 0
        assert prev_tour_step(-2, 4) == 0
        assert prev_tour_step(8, 4) == 3

    @pytest.mark.parametrize("total_steps", [0, -1])
    def test_tour_navigation_handles_non_positive_step_count(self, total_steps):
        assert next_tour_step(1, total_steps) == 0
        assert prev_tour_step(1, total_steps) == 0

    def test_open_close_and_reopen_tour_state(self):
        assert open_tour_state() == (True, 0)
        assert close_tour_state() == (False, 0)
        assert open_tour_state() == (True, 0)


class TestSavedPlaces:
    def test_parse_saved_places_deduplicates_city_names(self):
        places = parse_saved_places(
            '[{"city":"Bengaluru","label":"Home"},{"city":" bengaluru ","label":"Work"}]'
        )
        assert places == [{"city": "Bengaluru", "label": "Home"}]

    @pytest.mark.parametrize(
        "raw",
        [
            "not-json",
            "{}",
            '[{"city":"Delhi","label":"Invalid"}]',
            '[{"city":"123","label":"Home"}]',
        ],
    )
    def test_parse_saved_places_rejects_malformed_data(self, raw):
        with pytest.raises(ValueError):
            parse_saved_places(raw)

    def test_save_place_updates_existing_city_without_duplicates(self):
        places = save_place([], "Bengaluru", "Home")
        places = save_place(places, " bengaluru ", "Work")
        assert places == [{"city": "Bengaluru", "label": "Work"}]

    def test_save_place_caps_new_entries_but_allows_updates(self):
        places = []
        for city in ("Place Alpha", "Place Bravo", "Place Charlie", "Place Delta", "Place Echo"):
            places = save_place(places, city, "Other")
        assert len(places) == MAX_SAVED_PLACES
        assert save_place(places, "Place Alpha", "Home")[0]["label"] == "Home"
        with pytest.raises(ValueError, match="up to"):
            save_place(places, "Place Foxtrot", "Home")

    def test_remove_place_uses_case_insensitive_city_match(self):
        places = save_place([], "Bengaluru", "Home")
        assert remove_place(places, "bengaluru") == []

    def test_clicking_saved_place_fetches_air_quality(self, monkeypatch, sample_snapshot):
        fetched_cities = []
        monkeypatch.setattr(
            air_quality_module,
            "fetch_city_air_quality",
            lambda city: fetched_cities.append(city) or sample_snapshot,
        )
        monkeypatch.setattr(
            ai_advisor_module,
            "get_ai_advice",
            lambda **kwargs: "Test plan",
        )

        app = AppTest.from_file(Path(__file__).parents[1] / "app.py", default_timeout=20)
        app.session_state["saved_places"] = [{"city": "Bengaluru", "label": "Home"}]
        app.session_state["saved_places_loaded"] = True
        app.session_state["city_input"] = "Delhi"
        app.run()
        app.button(key="select_saved_place_0").click().run()

        assert not app.exception
        assert app.session_state["city_input"] == "Bengaluru"
        assert app.session_state["has_analyzed"] is True
        assert app.session_state["saved_places_message"] == ""
        assert fetched_cities == ["Bengaluru"]


class TestReportFormatting:
    def test_build_markdown_report_includes_current_metrics_and_advice(
        self, sample_snapshot, sample_metrics
    ):
        report = build_report_markdown(
            city="Delhi",
            snapshot=sample_snapshot,
            metrics=sample_metrics,
            sensitivity="Kids",
            has_purifier=True,
            commute_mode="Bus",
            commute_km=8.5,
            language="Hindi",
            advice="Choose public transit when practical.",
        )

        assert "# Urban Air Quality Action Plan — Delhi" in report
        assert "**CPCB AQI:** 185 (Moderate)" in report
        assert "PM2.5 72.5 µg/m³" in report
        assert "Monthly CO₂: 84.5 kg" in report
        assert "Kids | **Purifier Installed:** Yes" in report
        assert "Choose public transit when practical." in report
        assert "not medical advice" in report

    def test_build_plain_text_removes_markdown_formatting(self):
        report = build_report_text("# Plan\n\n**AQI:** 42\n\n## Advice\nBreathe easy.")

        assert report == "Plan\n\nAQI: 42\n\nAdvice\nBreathe easy."

    @pytest.mark.parametrize(
        ("city", "expected"),
        [
            (" Bengaluru, India! ", "bengaluru_india"),
            ("!!!", "air_quality"),
        ],
    )
    def test_slugify_filename(self, city, expected):
        assert slugify_filename(city) == expected


class TestApiKeyLoading:
    def test_missing_streamlit_secrets_returns_no_key(self, monkeypatch):
        import streamlit

        monkeypatch.setattr(ai_advisor_module, "load_dotenv", lambda: None)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.setattr(
            streamlit,
            "secrets",
            MagicMock(get=MagicMock(side_effect=StreamlitSecretNotFoundError("not configured"))),
        )

        assert ai_advisor_module._load_api_key() is None

    def test_unexpected_streamlit_secret_error_is_not_silenced(self, monkeypatch):
        import streamlit

        monkeypatch.setattr(ai_advisor_module, "load_dotenv", lambda: None)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.setattr(
            streamlit,
            "secrets",
            MagicMock(get=MagicMock(side_effect=RuntimeError("unexpected failure"))),
        )

        with pytest.raises(RuntimeError, match="unexpected failure"):
            ai_advisor_module._load_api_key()


class TestCpcbOverallAqi:
    def test_maximum_pollutant_sub_index(self):
        assert (
            calculate_cpcb_overall_aqi(
                pm25=72.5,
                pm10=300.0,
                no2=35.0,
                ozone=80.0,
            )
            == 250
        )

    def test_missing_pollutants_are_ignored(self):
        assert calculate_cpcb_overall_aqi(pm25=None, pm10=None, no2=35.0, ozone=None) == 44

    def test_no_available_pollutants_returns_none(self):
        assert calculate_cpcb_overall_aqi() is None


# ===========================================================================
# 2. sanitize_city_name
# ===========================================================================


class TestSanitizeCityName:
    def test_valid_ascii(self):
        assert sanitize_city_name("  Delhi  ") == "Delhi"

    def test_valid_with_hyphen(self):
        assert sanitize_city_name("Vishakhapatnam") == "Vishakhapatnam"

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="must not be empty"):
            sanitize_city_name("   ")

    def test_too_long_raises(self):
        with pytest.raises(ValueError, match="60 characters"):
            sanitize_city_name("A" * 61)

    def test_special_chars_raises(self):
        with pytest.raises(ValueError, match="may only contain"):
            sanitize_city_name("Delhi<script>")


# ===========================================================================
# 3. calculate_impact_metrics
# ===========================================================================


class TestCalculateImpactMetrics:
    """Impact metrics for various purifier + commute combinations."""

    def _snap(self, aqi: int, pm25: float = 50.0) -> AirQualitySnapshot:
        cat, emoji = get_aqi_category(aqi)
        return AirQualitySnapshot(
            city="Test",
            latitude=0.0,
            longitude=0.0,
            aqi=aqi,
            aqi_category=cat,
            aqi_emoji=emoji,
            pm25=pm25,
            pm10=0.0,
            no2=0.0,
            ozone=0.0,
            best_ventilation_window="06:00–08:00",
            cigarette_equivalent=round(pm25 / 22.0, 1),
        )

    # --- Purifier flag ---
    def test_no_purifier(self):
        m = calculate_impact_metrics(self._snap(100), False, "Car (Petrol)", 10.0)
        assert m.indoor_improvement_pct == 0.0

    def test_with_purifier(self):
        m = calculate_impact_metrics(self._snap(100), True, "Car (Petrol)", 10.0)
        assert m.indoor_improvement_pct == 80.0

    # --- CO2 calculation: Car (Petrol) 10 km one-way ---
    def test_car_petrol_co2(self):
        m = calculate_impact_metrics(self._snap(100), False, "Car (Petrol)", 10.0)
        # 0.192 kg/km × 10 km × 2 (round trip) = 3.84 kg/day
        assert m.daily_co2_kg == pytest.approx(3.84, abs=0.01)
        # 3.84 × 22 working days = 84.48 kg/month
        assert m.monthly_co2_kg == pytest.approx(84.48, abs=0.01)

    # --- Zero-emission modes ---
    def test_bicycle_zero_co2(self):
        m = calculate_impact_metrics(self._snap(50), False, "Bicycle", 5.0)
        assert m.daily_co2_kg == 0.0
        assert m.co2_saved_monthly_kg == 0.0

    def test_walking_zero_co2(self):
        m = calculate_impact_metrics(self._snap(50), False, "Walking", 2.0)
        assert m.daily_co2_kg == 0.0

    def test_electric_vehicle_low_co2(self):
        m = calculate_impact_metrics(self._snap(50), False, "Electric Vehicle", 10.0)
        # 0.025 kg/km × 20 km = 0.5 kg/day
        assert m.daily_co2_kg == pytest.approx(0.5, abs=0.01)

    # --- Metro switch savings ---
    def test_metro_saves_less_than_car(self):
        m_car = calculate_impact_metrics(self._snap(200), False, "Car (Petrol)", 15.0)
        m_metro = calculate_impact_metrics(self._snap(200), False, "Metro/Train", 15.0)
        assert m_car.co2_saved_monthly_kg > m_metro.co2_saved_monthly_kg

    def test_metro_already_no_saving(self):
        m = calculate_impact_metrics(self._snap(100), False, "Metro/Train", 10.0)
        # Metro IS the alternative — savings = 0
        assert m.co2_saved_monthly_kg == 0.0

    # --- Health risk labels ---
    def test_health_risk_good_aqi(self):
        m = calculate_impact_metrics(self._snap(30), False, "Walking", 1.0)
        assert m.health_risk_label == "Low"

    def test_health_risk_severe_aqi(self):
        m = calculate_impact_metrics(self._snap(450), False, "Car (Petrol)", 10.0)
        assert m.health_risk_label == "Hazardous"

    def test_health_risk_very_poor(self):
        m = calculate_impact_metrics(self._snap(380), False, "Car (Petrol)", 5.0)
        assert m.health_risk_label == "Very High"

    # --- Zero commute distance ---
    def test_zero_distance(self):
        m = calculate_impact_metrics(self._snap(100), False, "Car (Petrol)", 0.0)
        assert m.daily_co2_kg == 0.0
        assert m.monthly_co2_kg == 0.0
        assert m.co2_saved_monthly_kg == 0.0


# ===========================================================================
# 4. fetch_city_air_quality — mocked
# ===========================================================================

_MOCK_GEOCODE = {"results": [{"latitude": 28.6448, "longitude": 77.2167}]}

_MOCK_AIR_QUALITY = {
    "current": {
        "pm2_5": 72.5,
        "pm10": 140.0,
        "nitrogen_dioxide": 35.0,
        "ozone": 80.0,
        "european_aqi": 90,
    },
    "hourly": {
        "time": [f"2026-11-27T{hour:02d}:00" for hour in range(24)],
        "pm2_5": [
            60.0,
            55.0,
            50.0,
            48.0,
            46.0,
            44.0,
            43.0,
            45.0,
            70.0,
            90.0,
            100.0,
            95.0,
            90.0,
            88.0,
            85.0,
            83.0,
            80.0,
            75.0,
            72.0,
            68.0,
            65.0,
            62.0,
            60.0,
            58.0,
        ],
    },
}


class TestFetchCityAirQuality:
    @patch("urban_air_assistant.air_quality.requests.get")
    def test_geocoding_prioritizes_india_result(self, mock_get: MagicMock):
        geo_resp = MagicMock()
        geo_resp.raise_for_status.return_value = None
        geo_resp.json.return_value = {
            "results": [
                {"latitude": 51.5, "longitude": -0.1, "country_code": "GB"},
                {"latitude": 28.6, "longitude": 77.2, "country_code": "IN"},
            ]
        }
        mock_get.return_value = geo_resp

        lat, lon = _geocode_city("Delhi")

        assert (lat, lon) == (28.6, 77.2)
        params = mock_get.call_args.kwargs["params"]
        assert params["countryCode"] == "IN"

    @patch("urban_air_assistant.air_quality.requests.get")
    def test_success(self, mock_get: MagicMock):
        """Happy path: geocoding + AQ API both succeed."""
        geo_resp = MagicMock()
        geo_resp.raise_for_status.return_value = None
        geo_resp.json.return_value = _MOCK_GEOCODE

        aq_resp = MagicMock()
        aq_resp.raise_for_status.return_value = None
        aq_resp.json.return_value = _MOCK_AIR_QUALITY

        mock_get.side_effect = [geo_resp, aq_resp]

        snapshot = fetch_city_air_quality("Delhi")

        assert snapshot.city == "Delhi"
        assert snapshot.pm25 == pytest.approx(72.5)
        assert snapshot.pm10 == pytest.approx(140.0)
        assert snapshot.no2 == pytest.approx(35.0)
        assert snapshot.ozone == pytest.approx(80.0)
        assert snapshot.aqi > 0
        assert snapshot.aqi_category in {
            "Good",
            "Satisfactory",
            "Moderate",
            "Poor",
            "Very Poor",
            "Severe",
        }
        assert snapshot.hourly_times == [f"{hour:02d}:00" for hour in range(24)]
        assert snapshot.hourly_pm25 is not None
        assert len(snapshot.hourly_pm25) == 24
        # Best window should be a formatted time range
        assert ":" in snapshot.best_ventilation_window
        assert "–" in snapshot.best_ventilation_window

    @patch("urban_air_assistant.air_quality.requests.get")
    def test_city_not_found(self, mock_get: MagicMock):
        """Geocoding returns empty results → ValueError raised."""
        geo_resp = MagicMock()
        geo_resp.raise_for_status.return_value = None
        geo_resp.json.return_value = {"results": []}  # empty

        mock_get.return_value = geo_resp

        with pytest.raises(ValueError, match="not found"):
            fetch_city_air_quality("NonExistentXYZ123")

    @patch("urban_air_assistant.air_quality.requests.get")
    def test_missing_current_pollutants_remain_none(self, mock_get: MagicMock):
        geo_resp = MagicMock()
        geo_resp.raise_for_status.return_value = None
        geo_resp.json.return_value = _MOCK_GEOCODE

        aq_resp = MagicMock()
        aq_resp.raise_for_status.return_value = None
        aq_resp.json.return_value = {
            "current": {"pm2_5": None, "pm10": None, "nitrogen_dioxide": None, "ozone": None},
            "hourly": {"time": [], "pm2_5": []},
        }
        mock_get.side_effect = [geo_resp, aq_resp]

        snapshot = fetch_city_air_quality("Delhi")

        assert snapshot.pm25 is None
        assert snapshot.pm10 is None
        assert snapshot.no2 is None
        assert snapshot.ozone is None
        assert snapshot.cigarette_equivalent is None
        assert snapshot.aqi is None
        assert snapshot.aqi_category == "Unavailable"
        assert snapshot.best_ventilation_window == "Unavailable"

    @pytest.mark.parametrize(
        "hourly",
        [None, {}, {"pm2_5": []}, {"pm2_5": [None, "invalid"]}],
    )
    def test_best_window_is_unavailable_for_malformed_hourly_data(self, hourly):
        assert _find_best_ventilation_window(hourly) == "Unavailable"

    def test_safety_notice_is_added_for_high_or_missing_aqi(self):
        high_notice = _append_safety_notice("Open the windows.", 185, "English")
        assert "Open the windows." in high_notice
        assert "not a safe-ventilation recommendation" in high_notice

        missing_notice = _append_safety_notice("Plan.", None, "Hindi")
        assert "AQI उपलब्ध नहीं है" in missing_notice

    def test_no_safety_notice_for_good_aqi(self):
        assert _append_safety_notice("Plan.", 50, "English") == "Plan."

    @patch("urban_air_assistant.air_quality.requests.get")
    def test_cigarette_equivalent_calculated(self, mock_get: MagicMock):
        """Cigarette equivalent = pm25 / 22."""
        geo_resp = MagicMock()
        geo_resp.raise_for_status.return_value = None
        geo_resp.json.return_value = _MOCK_GEOCODE

        aq_resp = MagicMock()
        aq_resp.raise_for_status.return_value = None
        aq_resp.json.return_value = _MOCK_AIR_QUALITY

        mock_get.side_effect = [geo_resp, aq_resp]
        snapshot = fetch_city_air_quality("Delhi")

        expected = round(72.5 / 22.0, 1)
        assert snapshot.cigarette_equivalent == pytest.approx(expected, abs=0.1)

    @patch("urban_air_assistant.air_quality.requests.get")
    def test_best_ventilation_window_format(self, mock_get: MagicMock):
        """Best ventilation window should follow HH:MM–HH:MM format."""
        geo_resp = MagicMock()
        geo_resp.raise_for_status.return_value = None
        geo_resp.json.return_value = _MOCK_GEOCODE

        aq_resp = MagicMock()
        aq_resp.raise_for_status.return_value = None
        aq_resp.json.return_value = _MOCK_AIR_QUALITY

        mock_get.side_effect = [geo_resp, aq_resp]
        snapshot = fetch_city_air_quality("Delhi")

        parts = snapshot.best_ventilation_window.split("–")
        assert len(parts) == 2
        assert all(":" in p for p in parts)


class TestHourlyPm25Parsing:
    def test_present_hourly_data_is_prepared_for_chart(self, sample_snapshot):
        times = [f"2026-11-27T{hour:02d}:00" for hour in range(24)]
        values = [float(hour) for hour in range(24)]

        parsed = _parse_hourly_pm25({"time": times, "pm2_5": values})

        assert parsed is not None
        labels, concentrations = parsed
        assert labels == [f"{hour:02d}:00" for hour in range(24)]
        assert concentrations == values

        sample_snapshot.hourly_times = labels
        sample_snapshot.hourly_pm25 = concentrations
        chart_data = prepare_hourly_pm25_chart_data(sample_snapshot)
        assert chart_data is not None
        assert chart_data["Hour"] == labels
        assert chart_data["PM2.5 (µg/m³)"] == concentrations

    @pytest.mark.parametrize(
        "hourly",
        [
            {},
            {"time": [], "pm2_5": []},
            {
                "time": [f"2026-11-27T{hour:02d}:00" for hour in range(23)],
                "pm2_5": [float(hour) for hour in range(23)],
            },
            {"time": [f"2026-11-27T{hour:02d}:00" for hour in range(24)], "pm2_5": ["bad"] * 24},
        ],
    )
    def test_missing_empty_or_malformed_hourly_data_returns_none(self, hourly):
        assert _parse_hourly_pm25(hourly) is None

    def test_mismatched_hourly_arrays_return_none(self):
        times = [f"2026-11-27T{hour:02d}:00" for hour in range(24)]
        assert _parse_hourly_pm25({"time": times, "pm2_5": [1.0] * 23}) is None

    def test_chart_preparation_rejects_partial_snapshot(self, sample_snapshot):
        sample_snapshot.hourly_times = ["00:00"]
        sample_snapshot.hourly_pm25 = [10.0]
        assert prepare_hourly_pm25_chart_data(sample_snapshot) is None

    def test_chart_preparation_rejects_negative_or_malformed_values(self, sample_snapshot):
        sample_snapshot.hourly_times = [f"{hour:02d}:00" for hour in range(24)]
        sample_snapshot.hourly_pm25 = [10.0] * 23 + [-1.0]
        assert prepare_hourly_pm25_chart_data(sample_snapshot) is None

        sample_snapshot.hourly_pm25 = [10.0] * 23 + ["bad"]
        assert prepare_hourly_pm25_chart_data(sample_snapshot) is None

    @pytest.mark.parametrize("invalid", [float("nan"), float("inf"), True])
    def test_chart_preparation_rejects_non_finite_or_boolean_values(self, sample_snapshot, invalid):
        sample_snapshot.hourly_times = [f"{hour:02d}:00" for hour in range(24)]
        sample_snapshot.hourly_pm25 = [10.0] * 23 + [invalid]
        assert prepare_hourly_pm25_chart_data(sample_snapshot) is None


# ===========================================================================
# 5. ai_advisor — input sanitisation + fallback
# ===========================================================================


class TestSanitizeShortText:
    def test_strips_whitespace(self):
        assert _sanitize_short_text("  Mumbai  ", "City") == "Mumbai"

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="must not be empty"):
            _sanitize_short_text("", "City")

    def test_too_long_raises(self):
        with pytest.raises(ValueError, match="60 characters"):
            _sanitize_short_text("x" * 61, "City", 60)


class TestSanitizeEnum:
    def test_valid_option(self):
        assert _sanitize_enum("English", ("English", "Hindi"), "language") == "English"

    def test_invalid_option_raises(self):
        with pytest.raises(ValueError, match="Invalid language"):
            _sanitize_enum("French", ("English", "Hindi"), "language")


class TestGetAiAdvice:
    """Tests for get_ai_advice — focusing on fallback and sanitisation."""

    def test_invalid_sensitivity_raises(self, sample_snapshot, sample_metrics):
        with pytest.raises(ValueError, match="Invalid sensitivity"):
            get_ai_advice(
                sample_snapshot,
                sample_metrics,
                city="Delhi",
                sensitivity="Children",  # not in SENSITIVITY_OPTIONS
            )

    def test_invalid_commute_mode_raises(self, sample_snapshot, sample_metrics):
        with pytest.raises(ValueError, match="Invalid commute mode"):
            get_ai_advice(
                sample_snapshot,
                sample_metrics,
                city="Delhi",
                commute_mode="Hoverboard",  # not in COMMUTE_MODES
            )

    def test_invalid_language_raises(self, sample_snapshot, sample_metrics):
        with pytest.raises(ValueError, match="Invalid language"):
            get_ai_advice(
                sample_snapshot,
                sample_metrics,
                city="Delhi",
                language="French",
            )

    def test_city_too_long_raises(self, sample_snapshot, sample_metrics):
        with pytest.raises(ValueError, match="60 characters"):
            get_ai_advice(
                sample_snapshot,
                sample_metrics,
                city="A" * 61,
            )

    @patch("urban_air_assistant.ai_advisor._load_api_key", return_value=None)
    def test_fallback_when_no_api_key(self, _mock_key, sample_snapshot, sample_metrics):
        """No API key → deterministic fallback text returned, no crash."""
        result = get_ai_advice(sample_snapshot, sample_metrics, city="Delhi")
        assert "AI Advisor Offline" in result
        assert "Low-Emission Daily Routine" in result
        assert "Indoor Air Quality Hacks" in result

    @patch("urban_air_assistant.ai_advisor._load_api_key", return_value="fake-key")
    def test_fallback_on_api_exception(self, _mock_key, sample_snapshot, sample_metrics):
        """API exception → graceful fallback, no crash."""
        # Patch the genai module that get_ai_advice imports at call time
        mock_genai_module = MagicMock()
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = RuntimeError("rate limited")
        mock_genai_module.Client.return_value = mock_client

        import sys

        fake_google = MagicMock()
        fake_google.genai = mock_genai_module
        with patch.dict(sys.modules, {"google": fake_google, "google.genai": mock_genai_module}):
            result = get_ai_advice(sample_snapshot, sample_metrics, city="Delhi")

        # Should return fallback text or error mention, never crash
        assert isinstance(result, str)
        assert len(result) > 0
        # RuntimeError should appear in the graceful degradation note
        assert "RuntimeError" in result or "AI Advisor Offline" in result

    def test_fallback_contains_aqi_info(self, sample_snapshot, sample_metrics):
        """Fallback template embeds snapshot AQI."""
        result = _build_fallback(sample_snapshot, sample_metrics, "Car (Petrol)")
        assert str(sample_snapshot.aqi) in result
        assert sample_snapshot.aqi_category in result

    def test_fallback_purifier_note_present(self, sample_snapshot):
        """Purifier-active note appears when indoor_improvement_pct > 0."""
        metrics_with_purifier = ImpactMetrics(
            daily_co2_kg=3.84,
            monthly_co2_kg=84.48,
            alternative_co2_kg=18.04,
            co2_saved_monthly_kg=66.44,
            indoor_improvement_pct=80.0,
            health_risk_label="Moderate",
            health_risk_detail="Some effects.",
        )
        result = _build_fallback(sample_snapshot, metrics_with_purifier, "Car (Petrol)")
        assert "air purifier" in result.lower()

    def test_fallback_adapts_to_asthma_sensitivity(self, sample_snapshot, sample_metrics):
        result = _build_fallback(
            sample_snapshot,
            sample_metrics,
            "Car (Petrol)",
            sensitivity="Asthma",
            language="English",
        )
        assert "Asthma" in result
        assert "clinician's action plan" in result
        assert "Keep windows closed" in result
        assert "not a safe-ventilation recommendation" in result

    def test_fallback_adapts_to_hindi(self, sample_snapshot, sample_metrics):
        result = _build_fallback(
            sample_snapshot,
            sample_metrics,
            "Car (Petrol)",
            sensitivity="Kids",
            language="Hindi",
        )
        assert "हिंदी" in result
        assert "Kids" in result
        assert "खिड़कियाँ बंद रखें" in result
        assert "(a) कम उत्सर्जन वाली दिनचर्या" in result
        assert "(d) सीधे प्रभाव की व्याख्या" in result

    def test_fallback_adapts_to_telugu(self, sample_snapshot, sample_metrics):
        result = _build_fallback(
            sample_snapshot,
            sample_metrics,
            "Car (Petrol)",
            sensitivity="Elderly",
            language="Telugu",
        )
        assert "తెలుగు" in result
        assert "Elderly" in result
        assert "కిటికీలు మూసి ఉంచండి" in result
        assert "(a) తక్కువ ఉద్గారాల రోజువారీ అలవాట్లు" in result
        assert "(d) ప్రత్యక్ష ప్రభావం" in result

    def test_prompt_warns_against_unsafe_ventilation_guidance(
        self, sample_snapshot, sample_metrics
    ):
        prompt = _build_prompt(
            sample_snapshot,
            sample_metrics,
            city="Delhi",
            sensitivity="General",
            has_purifier=False,
            commute_mode="Car (Petrol)",
            commute_km=10.0,
            language="English",
        )
        assert "not a declaration that outdoor air is safe" in prompt
        assert "do not recommend opening windows" in prompt

    def test_negative_commute_km_clamped(self, sample_snapshot, sample_metrics):
        """Negative commute_km should not raise — clamped to 0."""
        with patch("urban_air_assistant.ai_advisor._load_api_key", return_value=None):
            result = get_ai_advice(
                sample_snapshot,
                sample_metrics,
                city="Delhi",
                commute_km=-5.0,
            )
        assert isinstance(result, str)
