"""Device-local storage component for saved places."""

import streamlit as st
from streamlit.components.v2.types import ComponentRenderer

_HTML = '<div id="urban-air-saved-places-store"></div>'

_JS = """\
export default function (component) {
  const { data, parentElement, setTriggerValue } = component
  const storageKey = "urban-air-assistant.saved-places.v1"
  const incomingPlaces = typeof data?.placesJson === "string" ? data.placesJson : "[]"

  const emitError = (error) => {
    const message = `Device storage is unavailable: ${error?.message || String(error)}`
    if (parentElement.__urbanAirSavedPlacesError !== message) {
      parentElement.__urbanAirSavedPlacesError = message
      setTriggerValue("storage_error", message)
    }
  }
  const clearError = () => {
    if (parentElement.__urbanAirSavedPlacesError) {
      parentElement.__urbanAirSavedPlacesError = ""
      setTriggerValue("storage_error", "")
    }
  }

  if (!parentElement.__urbanAirSavedPlacesLoaded) {
    parentElement.__urbanAirSavedPlacesLoaded = true
    try {
      const saved = window.localStorage.getItem(storageKey) || "[]"
      parentElement.__urbanAirSavedPlacesJson = saved
      setTriggerValue("saved_places_json", saved)
      clearError()
    } catch (error) {
      emitError(error)
    }
  } else {
    try {
      const stored = window.localStorage.getItem(storageKey) || "[]"
      if (stored !== incomingPlaces) {
        window.localStorage.setItem(storageKey, incomingPlaces)
      }
      parentElement.__urbanAirSavedPlacesJson = incomingPlaces
      clearError()
    } catch (error) {
      emitError(error)
    }
  }
}
"""


@st.cache_resource
def register_saved_places_store() -> ComponentRenderer:
    """Register and return the browser local-storage component."""
    return st.components.v2.component(
        "urban_air_assistant_saved_places_store",
        html=_HTML,
        js=_JS,
        isolate_styles=True,
    )
