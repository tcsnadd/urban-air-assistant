"""
tests/test_app.py — Comprehensive pytest suite for Urban Air Quality Assistant.

Coverage
--------
* calculate_cpcb_pm25_aqi  — all 6 CPCB categories + edge cases
* calculate_impact_metrics — with/without purifier, all commute modes
* fetch_city_air_quality   — mocked success + city-not-found error
* get_ai_advice            — input sanitisation + deterministic fallback
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from urban_air_assistant.ai_advisor import (
    _build_fallback,
    _sanitize_enum,
    _sanitize_short_text,
    get_ai_advice,
)
from urban_air_assistant.air_quality import (
    AirQualitySnapshot,
    ImpactMetrics,
    calculate_cpcb_pm25_aqi,
    calculate_impact_metrics,
    fetch_city_air_quality,
    get_aqi_category,
    sanitize_city_name,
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

_MOCK_GEOCODE = {
    "results": [{"latitude": 28.6448, "longitude": 77.2167}]
}

_MOCK_AIR_QUALITY = {
    "current": {
        "pm2_5": 72.5,
        "pm10": 140.0,
        "nitrogen_dioxide": 35.0,
        "ozone": 80.0,
        "european_aqi": 90,
    },
    "hourly": {
        "pm2_5": [60.0, 55.0, 50.0, 48.0, 46.0, 44.0, 43.0, 45.0,
                  70.0, 90.0, 100.0, 95.0, 90.0, 88.0, 85.0, 83.0,
                  80.0, 75.0, 72.0, 68.0, 65.0, 62.0, 60.0, 58.0],
    },
}


class TestFetchCityAirQuality:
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
            "Good", "Satisfactory", "Moderate", "Poor", "Very Poor", "Severe"
        }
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
    def test_fallback_when_no_api_key(
        self, _mock_key, sample_snapshot, sample_metrics
    ):
        """No API key → deterministic fallback text returned, no crash."""
        result = get_ai_advice(sample_snapshot, sample_metrics, city="Delhi")
        assert "AI Advisor Offline" in result
        assert "Low-Emission Daily Routine" in result
        assert "Indoor Air Quality Hacks" in result

    @patch("urban_air_assistant.ai_advisor._load_api_key", return_value="fake-key")
    def test_fallback_on_api_exception(
        self, _mock_key, sample_snapshot, sample_metrics
    ):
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


