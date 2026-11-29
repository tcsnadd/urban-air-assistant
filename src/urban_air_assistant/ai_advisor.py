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
from streamlit.errors import StreamlitSecretNotFoundError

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

_FALLBACK_TEMPLATES = {
    "English": """\
## ⚠️ AI Advisor Offline

The Gemini API is unavailable. This general plan is based on CPCB AQI **{aqi}** ({category}).

### (a) Low-Emission Daily Routine
- {routine_guidance}
- Prefer public transit, walking, or cycling when practical to reduce vehicle emissions.
- Household sensitivity: {sensitivity}. {sensitivity_guidance}

### (b) Low-Cost Indoor Air Quality Hacks
- Keep windows closed while outdoor air is polluted; use a correctly sized HEPA purifier if available.
- Damp-mop and avoid incense, candles, smoking, and dry sweeping indoors.
- Use a kitchen exhaust fan while cooking.

### (c) Sustainable Alternatives
- Switching from {commute_mode} to Metro/Train could save **{co2_saved:.1f} kg CO₂/month**.
- Choose electric cooking when practical to reduce indoor combustion emissions.

### (d) Direct Impact Explanation
Your commute emits **{daily_co2:.2f} kg CO₂/day** ({monthly_co2:.1f} kg/month).
At PM2.5 of {pm25} µg/m³, the estimated exposure equivalent is **{cigarettes} cigarettes/day**.
{purifier_note}
""",
    "Hindi": """\
## ⚠️ AI Advisor Offline — सलाह उपलब्ध नहीं

Gemini API उपलब्ध नहीं है। यह सामान्य योजना CPCB AQI **{aqi}** ({category}) पर आधारित है।
भाषा: हिंदी।

### (a) कम उत्सर्जन वाली दिनचर्या
- {routine_guidance}
- संभव हो तो सार्वजनिक परिवहन, पैदल चलना या साइकिल चुनें।
- परिवार का संवेदनशीलता समूह: {sensitivity}. {sensitivity_guidance}

### (b) कम लागत वाले घरेलू वायु-गुणवत्ता उपाय
- बाहरी हवा प्रदूषित होने पर खिड़कियाँ बंद रखें; उपलब्ध हो तो सही क्षमता वाला HEPA purifier चलाएँ।
- गीले पोछे का उपयोग करें; अगरबत्ती, मोमबत्ती, धूम्रपान और सूखी झाड़ू से बचें।
- खाना बनाते समय रसोई का exhaust fan चलाएँ।

### (c) टिकाऊ विकल्प
- {commute_mode} से Metro/Train पर जाने से **{co2_saved:.1f} kg CO₂/माह** की बचत हो सकती है।
- घर के अंदर दहन उत्सर्जन घटाने के लिए संभव हो तो electric cooking अपनाएँ।

### (d) सीधे प्रभाव की व्याख्या
आपका commute **{daily_co2:.2f} kg CO₂/दिन** ({monthly_co2:.1f} kg/माह) उत्सर्जित करता है।
PM2.5 {pm25} µg/m³ पर अनुमानित exposure equivalent **{cigarettes} cigarettes/दिन** है।
{purifier_note}
""",
    "Telugu": """\
## ⚠️ AI Advisor Offline — సలహా అందుబాటులో లేదు

Gemini API అందుబాటులో లేదు. ఈ సాధారణ ప్రణాళిక CPCB AQI **{aqi}** ({category}) ఆధారంగా రూపొందించబడింది.
భాష: తెలుగు.

### (a) తక్కువ ఉద్గారాల రోజువారీ అలవాట్లు
- {routine_guidance}
- సాధ్యమైనప్పుడు ప్రజా రవాణా, నడక లేదా సైకిల్‌ను ఎంచుకోండి.
- కుటుంబ సున్నితత్వ సమూహం: {sensitivity}. {sensitivity_guidance}

### (b) తక్కువ ఖర్చుతో ఇంటి గాలి నాణ్యత మెరుగుపరచడం
- బయట గాలి కలుషితంగా ఉన్నప్పుడు కిటికీలు మూసి ఉంచండి; అందుబాటులో ఉంటే సరైన సామర్థ్యం గల HEPA purifier వాడండి.
- తడి మాప్ వాడండి; అగరబత్తి, కొవ్వొత్తులు, ధూమపానం మరియు పొడి ఊడ్చడం నివారించండి.
- వంట సమయంలో వంటగది ఎగ్జాస్ట్ ఫ్యాన్ నడపండి.

### (c) స్థిరమైన ప్రయాణ ప్రత్యామ్నాయాలు
- {commute_mode} నుంచి Metro/Train‌కు మారితే నెలకు **{co2_saved:.1f} kg CO₂** ఆదా కావచ్చు.
- ఇంటి దహన ఉద్గారాలను తగ్గించేందుకు సాధ్యమైనప్పుడు ఎలక్ట్రిక్ వంటను ఎంచుకోండి.

### (d) ప్రత్యక్ష ప్రభావం
మీ ప్రయాణం రోజుకు **{daily_co2:.2f} kg CO₂** ({monthly_co2:.1f} kg/నెల) విడుదల చేస్తుంది.
PM2.5 {pm25} µg/m³ వద్ద అంచనా exposure equivalent రోజుకు **{cigarettes} cigarettes**.
{purifier_note}
""",
}

_SENSITIVITY_GUIDANCE = {
    "English": {
        "General": "Follow the AQI-based precautions shown above.",
        "Kids": "For children, keep outdoor exertion low during poor air quality.",
        "Elderly": "For older adults, limit exposure and seek care for concerning symptoms.",
        "Asthma": "For asthma, avoid known triggers and follow your clinician's action plan.",
    },
    "Hindi": {
        "General": "ऊपर दिए गए AQI-आधारित सावधानियों का पालन करें।",
        "Kids": "बच्चों के लिए खराब हवा में बाहरी मेहनत वाली गतिविधियाँ कम रखें।",
        "Elderly": "बुज़ुर्गों का exposure सीमित रखें और चिंताजनक लक्षणों पर चिकित्सकीय सलाह लें।",
        "Asthma": "अस्थमा में ज्ञात triggers से बचें और अपने डॉक्टर की योजना का पालन करें।",
    },
    "Telugu": {
        "General": "పైన సూచించిన AQI ఆధారిత జాగ్రత్తలను పాటించండి.",
        "Kids": "పిల్లలకు గాలి నాణ్యత బాగా లేనప్పుడు బయట శ్రమతో కూడిన కార్యకలాపాలను తగ్గించండి.",
        "Elderly": "వృద్ధులు కాలుష్యానికి గురికావడాన్ని తగ్గించి, ఆందోళనకర లక్షణాలుంటే వైద్య సలహా పొందాలి.",
        "Asthma": "ఆస్తమా ఉన్నవారు తెలిసిన ప్రేరకాలను నివారించి, వైద్యుడు సూచించిన కార్యాచరణ ప్రణాళికను పాటించాలి.",
    },
}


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

    # Attempt Streamlit secrets (only available when configured for the app).
    try:
        import streamlit as st  # noqa: PLC0415

        key = st.secrets.get("GEMINI_API_KEY")  # type: ignore[attr-defined]
        if key:
            return str(key).strip()
    except StreamlitSecretNotFoundError:
        return None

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
    pm25 = f"{snapshot.pm25:.1f}" if snapshot.pm25 is not None else "unavailable"
    pm10 = f"{snapshot.pm10:.1f}" if snapshot.pm10 is not None else "unavailable"
    no2 = f"{snapshot.no2:.1f}" if snapshot.no2 is not None else "unavailable"
    ozone = f"{snapshot.ozone:.1f}" if snapshot.ozone is not None else "unavailable"
    cigarettes = (
        f"{snapshot.cigarette_equivalent:.1f}"
        if snapshot.cigarette_equivalent is not None
        else "unavailable"
    )
    language_instruction = (
        f"Respond entirely in {language}. "
        if language != "English"
        else ""
    )
    return f"""\
{language_instruction}You are an expert urban air-quality and sustainability advisor for Indian cities.

CURRENT AIR QUALITY in {city}:
- CPCB AQI: {snapshot.aqi} ({snapshot.aqi_category})
- PM2.5: {pm25} µg/m³  |  PM10: {pm10} µg/m³
- NO₂: {no2} µg/m³     |  Ozone: {ozone} µg/m³
- Lowest-PM2.5 two-hour forecast window: {snapshot.best_ventilation_window}
- Cigarette-equivalent exposure: {cigarettes} cigarettes/day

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

SAFETY RULES:
- The lowest-PM2.5 two-hour window is only a relative minimum, not a declaration that outdoor air is safe.
- Since the CPCB AQI is {snapshot.aqi}, do not recommend opening windows or exercising outdoors when AQI is above 100. Advise keeping windows closed and avoiding outdoor exertion.
- Never contradict the health-risk guidance above. Do not claim houseplants meaningfully remove PM2.5 or present estimates as guaranteed outcomes.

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
        return _build_fallback(
            snapshot,
            metrics,
            commute_mode,
            sensitivity=sensitivity,
            language=language,
        )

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
        if response.text:
            return _append_safety_notice(response.text, snapshot.aqi, language)
        return _build_fallback(
            snapshot,
            metrics,
            commute_mode,
            sensitivity=sensitivity,
            language=language,
        )
    except Exception as exc:  # noqa: BLE001
        # Rate limit, auth error, network issue — degrade gracefully
        fallback = _build_fallback(
            snapshot,
            metrics,
            commute_mode,
            sensitivity=sensitivity,
            language=language,
        )
        return f"{fallback}\n\n---\n*AI unavailable: {type(exc).__name__}*"


def _append_safety_notice(advice: str, aqi: int | None, language: str) -> str:
    """Keep high/unavailable AQI caveats adjacent to generated advice."""
    if aqi is not None and aqi <= 100:
        return advice

    notices = {
        "English": (
            "**Safety notice:** The lowest-PM2.5 period is not a safe-ventilation "
            "recommendation. Keep windows closed when outdoor air is polluted and "
            "avoid outdoor exertion. Current AQI is unavailable."
            if aqi is None
            else "**Safety notice:** The lowest-PM2.5 period is not a safe-ventilation "
            "recommendation. Keep windows closed while outdoor air is polluted and "
            "avoid outdoor exertion."
        ),
        "Hindi": (
            "**सुरक्षा सूचना:** AQI उपलब्ध नहीं है। हवा की स्थिति की पुष्टि किए बिना "
            "खिड़कियाँ खोलने या बाहर व्यायाम करने की सलाह न मानें।"
            if aqi is None
            else "**सुरक्षा सूचना:** सबसे कम PM2.5 वाला समय सुरक्षित ventilation का "
            "संकेत नहीं है। प्रदूषण के समय खिड़कियाँ बंद रखें और बाहर की मेहनत वाली "
            "गतिविधियों से बचें।"
        ),
        "Telugu": (
            "**భద్రతా సూచన:** AQI అందుబాటులో లేదు. గాలి పరిస్థితిని నిర్ధారించకుండా "
            "కిటికీలు తెరవడం లేదా బయట వ్యాయామం చేయడం వద్దు."
            if aqi is None
            else "**భద్రతా సూచన:** తక్కువ PM2.5 సమయం సురక్షిత గాలి మార్పిడికి సూచన కాదు. "
            "కాలుష్యం ఉన్నప్పుడు కిటికీలు మూసి ఉంచి, బయట శ్రమతో కూడిన కార్యకలాపాలను తగ్గించండి."
        ),
    }
    return f"{advice}\n\n---\n\n{notices.get(language, notices['English'])}"


# ---------------------------------------------------------------------------
# Fallback builder
# ---------------------------------------------------------------------------


def _build_fallback(
    snapshot: AirQualitySnapshot,
    metrics: ImpactMetrics,
    commute_mode: str,
    sensitivity: str = "General",
    language: str = "English",
) -> str:
    pm25 = f"{snapshot.pm25:.1f}" if snapshot.pm25 is not None else "unavailable"
    cigarettes = (
        f"{snapshot.cigarette_equivalent:.1f}"
        if snapshot.cigarette_equivalent is not None
        else "unavailable"
    )
    if language == "Hindi":
        if snapshot.aqi is None:
            routine_guidance = (
                "वर्तमान AQI उपलब्ध नहीं है। हवा की सुरक्षा की पुष्टि किए बिना "
                "खिड़कियाँ खोलने या बाहर व्यायाम करने की सलाह न मानें।"
            )
        elif snapshot.aqi > 100:
            routine_guidance = (
                f"वर्तमान AQI {snapshot.aqi} है। खिड़कियाँ बंद रखें और "
                f"{snapshot.best_ventilation_window} को सुरक्षित ventilation समय न मानें।"
            )
        else:
            routine_guidance = (
                f"{snapshot.best_ventilation_window} सबसे कम PM2.5 वाला समय है; "
                "खिड़कियाँ तभी खोलें जब बाहर की हवा घर के अंदर से साफ हो।"
            )
        purifier_note = (
            "आपके purifier का अनुमानित indoor सुधार "
            f"~{metrics.indoor_improvement_pct:.0f}% है; वास्तविक परिणाम अलग हो सकते हैं।"
            if metrics.indoor_improvement_pct > 0
            else "HEPA purifier उपलब्ध हो तो उसका उपयोग करें; वास्तविक परिणाम अलग हो सकते हैं।"
        )
    elif language == "Telugu":
        if snapshot.aqi is None:
            routine_guidance = (
                "ప్రస్తుత AQI అందుబాటులో లేదు. గాలి సురక్షితమని నిర్ధారించకుండా "
                "కిటికీలు తెరవడం లేదా బయట వ్యాయామం చేయడం వద్దు."
            )
        elif snapshot.aqi > 100:
            routine_guidance = (
                f"ప్రస్తుత AQI {snapshot.aqi}. కిటికీలు మూసి ఉంచండి; "
                f"{snapshot.best_ventilation_window} సమయాన్ని సురక్షిత గాలి మార్పిడి సమయంగా భావించవద్దు."
            )
        else:
            routine_guidance = (
                f"{snapshot.best_ventilation_window} తక్కువ PM2.5 ఉన్న సమయం; "
                "బయటి గాలి ఇంటి గాలికంటే శుభ్రంగా ఉన్నప్పుడే కిటికీలు తెరవండి."
            )
        purifier_note = (
            "మీ purifier వల్ల అంచనా indoor మెరుగుదల "
            f"~{metrics.indoor_improvement_pct:.0f}%; వాస్తవ ఫలితాలు మారవచ్చు."
            if metrics.indoor_improvement_pct > 0
            else "HEPA purifier అందుబాటులో ఉంటే వాడండి; వాస్తవ ఫలితాలు మారవచ్చు."
        )
    else:
        if snapshot.aqi is None:
            routine_guidance = (
                "Current AQI is unavailable. Do not assume outdoor air is safe; "
                "check current conditions before opening windows or exercising outside."
            )
        elif snapshot.aqi > 100:
            routine_guidance = (
                f"AQI is {snapshot.aqi}. Keep windows closed; "
                f"{snapshot.best_ventilation_window} is not a safe-ventilation recommendation."
            )
        else:
            routine_guidance = (
                f"{snapshot.best_ventilation_window} is the relative PM2.5 minimum; "
                "open windows only if outdoor air is cleaner than indoors."
            )
        purifier_note = (
            f"Your air purifier's estimated indoor improvement is "
            f"~{metrics.indoor_improvement_pct:.0f}%; actual results vary."
            if metrics.indoor_improvement_pct > 0
            else "Use a HEPA purifier if available; actual results vary."
        )

    template = _FALLBACK_TEMPLATES.get(language, _FALLBACK_TEMPLATES["English"])
    sensitivity_guidance = _SENSITIVITY_GUIDANCE.get(
        language, _SENSITIVITY_GUIDANCE["English"]
    ).get(sensitivity, _SENSITIVITY_GUIDANCE["English"]["General"])
    return template.format(
        aqi=snapshot.aqi,
        category=snapshot.aqi_category,
        routine_guidance=routine_guidance,
        sensitivity=sensitivity,
        sensitivity_guidance=sensitivity_guidance,
        commute_mode=commute_mode,
        co2_saved=metrics.co2_saved_monthly_kg,
        daily_co2=metrics.daily_co2_kg,
        monthly_co2=metrics.monthly_co2_kg,
        pm25=pm25,
        cigarettes=cigarettes,
        purifier_note=purifier_note,
    )
