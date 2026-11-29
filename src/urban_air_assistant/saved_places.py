"""Pure helpers for managing a user's device-local saved places."""

import json
from typing import TypedDict

from urban_air_assistant.air_quality import sanitize_city_name

PLACE_LABELS = ("Home", "Work", "Other")
MAX_SAVED_PLACES = 5


class SavedPlace(TypedDict):
    city: str
    label: str


def parse_saved_places(raw: str) -> list[SavedPlace]:
    """Parse and validate a JSON list of saved places."""
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Saved places on this device contain invalid data.") from exc

    if not isinstance(value, list):
        raise ValueError("Saved places on this device must be a list.")

    places: list[SavedPlace] = []
    seen_cities: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("A saved place has an invalid format.")

        city, label = item.get("city"), item.get("label")
        if not isinstance(city, str) or not isinstance(label, str) or label not in PLACE_LABELS:
            raise ValueError("A saved place has an invalid city or label.")
        try:
            clean_city = sanitize_city_name(city)
        except ValueError as exc:
            raise ValueError("A saved place has an invalid city name.") from exc

        normalized_city = clean_city.casefold()
        if normalized_city in seen_cities:
            continue
        seen_cities.add(normalized_city)
        places.append({"city": clean_city, "label": label})

    if len(places) > MAX_SAVED_PLACES:
        raise ValueError(f"You can save up to {MAX_SAVED_PLACES} places.")
    return places


def save_place(places: list[SavedPlace], city: str, label: str) -> list[SavedPlace]:
    """Return a new list with the city added or its existing label updated."""
    if label not in PLACE_LABELS:
        raise ValueError("Choose Home, Work, or Other for the place label.")
    clean_city = sanitize_city_name(city)
    updated = list(places)
    normalized_city = clean_city.casefold()

    for index, place in enumerate(updated):
        if place["city"].casefold() == normalized_city:
            updated[index] = {"city": place["city"], "label": label}
            return updated

    if len(updated) >= MAX_SAVED_PLACES:
        raise ValueError(f"You can save up to {MAX_SAVED_PLACES} places.")
    updated.append({"city": clean_city, "label": label})
    return updated


def remove_place(places: list[SavedPlace], city: str) -> list[SavedPlace]:
    """Return saved places without the matching city."""
    normalized_city = sanitize_city_name(city).casefold()
    return [place for place in places if place["city"].casefold() != normalized_city]
