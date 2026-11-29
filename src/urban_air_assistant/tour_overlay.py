"""Inline Streamlit component for the guided-tour spotlight overlay."""

import streamlit as st
from streamlit.components.v2.types import ComponentRenderer

_HTML = """
<div id="urban-air-tour-root"></div>
"""

_CSS = """
:host {
    position: fixed;
    inset: 0;
    z-index: 2147483000;
    pointer-events: none;
}

#urban-air-tour-root {
    position: fixed;
    inset: 0;
    z-index: 2147483000;
    pointer-events: none;
    font-family: var(--st-font, sans-serif);
}

.tour-backdrop {
    position: fixed;
    inset: 0;
    width: 100vw;
    height: 100vh;
    pointer-events: none;
}

.tour-backdrop path {
    fill: rgba(10, 18, 30, 0.72);
    fill-rule: evenodd;
    pointer-events: visiblePainted;
}

.tour-spotlight {
    position: fixed;
    box-sizing: border-box;
    border: 2px solid #ffffff;
    border-radius: 12px;
    box-shadow: 0 0 0 2px #2d6a4f;
    pointer-events: none;
    transition: left 180ms ease, top 180ms ease, width 180ms ease, height 180ms ease;
}

.tour-card {
    position: fixed;
    box-sizing: border-box;
    width: min(340px, calc(100vw - 32px));
    max-height: calc(100vh - 32px);
    overflow-y: auto;
    padding: 20px;
    color: var(--st-text-color, #18212f);
    background: var(--st-background-color, #ffffff);
    border: 1px solid var(--st-border-color, #d7dde5);
    border-radius: 16px;
    box-shadow: 0 16px 48px rgba(0, 0, 0, 0.3);
    pointer-events: auto;
}

.tour-card:focus {
    outline: 3px solid #2d6a4f;
    outline-offset: 3px;
}

.tour-card-top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
}

.tour-step-count {
    margin: 0 0 8px;
    color: #2d6a4f;
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
}

.tour-title {
    margin: 0;
    font-size: 1.15rem;
    line-height: 1.35;
}

.tour-description {
    margin: 12px 0 18px;
    font-size: 0.95rem;
    line-height: 1.55;
}

.tour-close {
    flex: 0 0 auto;
    width: 32px;
    height: 32px;
    padding: 0;
    color: inherit;
    background: transparent;
    border: 1px solid var(--st-border-color, #d7dde5);
    border-radius: 50%;
    font-size: 1.25rem;
    line-height: 1;
    cursor: pointer;
}

.tour-progress {
    height: 4px;
    margin: 0 0 18px;
    overflow: hidden;
    background: var(--st-secondary-background-color, #edf1f5);
    border-radius: 4px;
}

.tour-progress-fill {
    height: 100%;
    background: #2d6a4f;
    transition: width 180ms ease;
}

.tour-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
}

.tour-actions button {
    min-height: 40px;
    padding: 8px 13px;
    color: var(--st-text-color, #18212f);
    background: var(--st-background-color, #ffffff);
    border: 1px solid var(--st-border-color, #d7dde5);
    border-radius: 8px;
    font: inherit;
    font-size: 0.9rem;
    font-weight: 600;
    cursor: pointer;
}

.tour-actions button:focus-visible,
.tour-close:focus-visible {
    outline: 3px solid #2d6a4f;
    outline-offset: 2px;
}

.tour-actions button:disabled {
    opacity: 0.5;
    cursor: not-allowed;
}

.tour-actions .tour-next {
    color: #ffffff;
    background: #2d6a4f;
    border-color: #2d6a4f;
}

@media (max-width: 640px) {
    .tour-card {
        left: 12px !important;
        top: auto !important;
        bottom: 12px;
        width: calc(100vw - 24px);
        max-height: min(45vh, 360px);
        padding: 16px;
    }

    .tour-card.tour-card--top {
        top: 12px !important;
        bottom: auto;
    }

    .tour-description {
        font-size: 0.9rem;
    }
}

@media (prefers-reduced-motion: reduce) {
    .tour-spotlight,
    .tour-progress-fill {
        transition: none;
    }
}
"""

_JS = """\
export default function (component) {
  const { data, parentElement, setTriggerValue } = component
  const root = parentElement.querySelector("#urban-air-tour-root")
  if (!root) return

  const emit = (action) => setTriggerValue("action", action)
  parentElement.__urbanAirTourEmit = emit
  parentElement.__urbanAirTourOpen = Boolean(data?.open)

  if (!parentElement.__urbanAirTourListeners) {
    const onKeydown = (event) => {
      if (!parentElement.__urbanAirTourOpen) return
      if (event.key === "Escape") {
        parentElement.__urbanAirTourEmit("skip")
        return
      }
      if (event.key !== "Tab") return
      const dialog = root.querySelector(".tour-card")
      if (!dialog) return
      const buttons = Array.from(dialog.querySelectorAll("button:not(:disabled)"))
      const first = buttons[0]
      const last = buttons[buttons.length - 1]
      if (!first || !last) return
      const active = root.getRootNode().activeElement || event.target
      if (!dialog.contains(active)) {
        event.preventDefault()
        const destination = event.shiftKey ? last : first
        destination.focus()
      } else if (event.shiftKey && active === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && active === last) {
        event.preventDefault()
        first.focus()
      }
    }
    const onResize = () => parentElement.__urbanAirTourLayout?.()
    parentElement.__urbanAirTourListeners = { onKeydown, onResize }
    document.addEventListener("keydown", onKeydown)
    window.addEventListener("resize", onResize)
  }

  if (!data?.open) {
    root.replaceChildren()
    if (parentElement.__urbanAirTourWasOpen) {
      document.querySelector(".st-key-open_tour_button button")?.focus({ preventScroll: true })
      parentElement.__urbanAirTourWasOpen = false
    }
    return () => {
      const listeners = parentElement.__urbanAirTourListeners
      if (listeners) {
        document.removeEventListener("keydown", listeners.onKeydown)
        window.removeEventListener("resize", listeners.onResize)
        delete parentElement.__urbanAirTourListeners
      }
    }
  }

  parentElement.__urbanAirTourWasOpen = true
  root.replaceChildren()

  const backdrop = document.createElementNS("http://www.w3.org/2000/svg", "svg")
  backdrop.setAttribute("class", "tour-backdrop")
  backdrop.setAttribute("aria-hidden", "true")
  const backdropPath = document.createElementNS("http://www.w3.org/2000/svg", "path")
  backdrop.append(backdropPath)

  const spotlights = document.createElement("div")
  const card = document.createElement("section")
  let focusTimeout
  card.className = "tour-card"
  card.setAttribute("role", "dialog")
  card.setAttribute("aria-modal", "true")
  card.setAttribute("aria-labelledby", "urban-air-tour-title")
  card.tabIndex = -1
  card.innerHTML = `
    <div class="tour-card-top">
      <div>
        <p class="tour-step-count"></p>
        <h2 class="tour-title" id="urban-air-tour-title"></h2>
      </div>
      <button class="tour-close" type="button" aria-label="Close tour">×</button>
    </div>
    <div class="tour-progress" role="progressbar" aria-valuemin="1" aria-valuemax="4">
      <div class="tour-progress-fill"></div>
    </div>
    <p class="tour-description"></p>
    <div class="tour-actions">
      <button class="tour-back" type="button">Back</button>
      <button class="tour-skip" type="button">Skip</button>
      <button class="tour-next" type="button">Next</button>
    </div>
  `

  const step = Number(data.step) || 0
  const total = Math.max(1, Number(data.totalSteps) || 1)
  card.querySelector(".tour-step-count").textContent = `Step ${step + 1} of ${total}`
  card.querySelector(".tour-title").textContent = data.title || ""
  card.querySelector(".tour-description").textContent = data.description || ""
  card.querySelector(".tour-progress-fill").style.width = `${((step + 1) / total) * 100}%`
  card.querySelector(".tour-progress").setAttribute("aria-valuenow", String(step + 1))

  const backButton = card.querySelector(".tour-back")
  const skipButton = card.querySelector(".tour-skip")
  const nextButton = card.querySelector(".tour-next")
  backButton.disabled = step === 0
  nextButton.textContent = step === total - 1 ? "Done" : "Next"
  backButton.onclick = () => emit("back")
  skipButton.onclick = () => emit("skip")
  nextButton.onclick = () => emit("next")
  card.querySelector(".tour-close").onclick = () => emit("skip")

  root.append(backdrop, spotlights, card)

  const selectorList = Array.isArray(data.targetSelectors) ? data.targetSelectors : []
  const getTargetElements = () => selectorList
    .map((selector) => document.querySelector(selector))
    .filter((element) => {
      if (!element) return false
      const rect = element.getBoundingClientRect()
      const style = window.getComputedStyle(element)
      return rect.width > 0 && rect.height > 0 && rect.right > 0 &&
        rect.left < window.innerWidth && style.visibility !== "hidden" &&
        style.display !== "none"
    })
  let didScroll = false
  let observer
  let revealTimeout
  const scrollToTargets = () => {
    const targets = getTargetElements()
    if (!targets.length || didScroll) return
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth"
    targets[0].scrollIntoView({ behavior: motion, block: "center", inline: "nearest" })
    didScroll = true
  }

  const layout = () => {
    const targets = getTargetElements()
    const rects = targets.map((element) => {
      const rect = element.getBoundingClientRect()
      const pad = 7
      return {
        left: Math.max(4, rect.left - pad),
        top: Math.max(4, rect.top - pad),
        right: Math.min(window.innerWidth - 4, rect.right + pad),
        bottom: Math.min(window.innerHeight - 4, rect.bottom + pad),
      }
    }).filter((rect) => rect.right > rect.left && rect.bottom > rect.top)

    const width = window.innerWidth
    const height = window.innerHeight
    backdrop.setAttribute("viewBox", `0 0 ${width} ${height}`)
    const holes = rects.map((rect) =>
      `M${rect.left} ${rect.top}h${rect.right - rect.left}v${rect.bottom - rect.top}` +
      `h-${rect.right - rect.left}Z`
    ).join(" ")
    backdropPath.setAttribute("d", `M0 0H${width}V${height}H0Z ${holes}`)

    spotlights.replaceChildren()
    for (const rect of rects) {
      const ring = document.createElement("div")
      ring.className = "tour-spotlight"
      ring.style.left = `${rect.left}px`
      ring.style.top = `${rect.top}px`
      ring.style.width = `${rect.right - rect.left}px`
      ring.style.height = `${rect.bottom - rect.top}px`
      spotlights.append(ring)
    }

    const cardRect = card.getBoundingClientRect()
    const target = rects[0]
    if (!target) {
      card.style.visibility = "visible"
      card.style.left = `${Math.max(12, (width - cardRect.width) / 2)}px`
      card.style.top = `${Math.max(12, (height - cardRect.height) / 2)}px`
      return
    }

    card.style.visibility = "visible"
    const gap = 16
    if (width <= 640) {
      card.classList.toggle(
        "tour-card--top",
        target.bottom + gap + cardRect.height > height - 12
      )
      card.style.left = "12px"
      return
    }
    card.classList.remove("tour-card--top")
    let left = target.right + gap
    let top = target.top
    if (left + cardRect.width > width - 12) {
      left = target.left - cardRect.width - gap
    }
    if (left < 12 || left + cardRect.width > width - 12) {
      left = Math.max(12, Math.min(target.left, width - cardRect.width - 12))
      if (target.bottom + gap + cardRect.height <= height - 12) {
        top = target.bottom + gap
      } else {
        top = target.top - cardRect.height - gap
      }
    }
    top = Math.max(12, Math.min(top, height - cardRect.height - 12))
    card.style.left = `${left}px`
    card.style.top = `${top}px`
  }

  parentElement.__urbanAirTourLayout = layout
  card.style.visibility = "hidden"
  if (selectorList.length && !selectorList.every((selector) => document.querySelector(selector))) {
    observer = new MutationObserver(() => {
      if (!selectorList.every((selector) => document.querySelector(selector))) return
      observer.disconnect()
      scrollToTargets()
      requestAnimationFrame(() => {
        layout()
        card.querySelector(".tour-close").focus()
        focusTimeout = window.setTimeout(
          () => card.querySelector(".tour-close").focus(),
          50
        )
        window.setTimeout(layout, 250)
      })
    })
    observer.observe(document.body, { childList: true, subtree: true })
    revealTimeout = window.setTimeout(() => {
      card.style.visibility = "visible"
      layout()
    }, 1200)
  } else {
    scrollToTargets()
  }

  requestAnimationFrame(() => {
    layout()
    window.setTimeout(layout, 250)
  })

  return () => {
    observer?.disconnect()
    if (revealTimeout) window.clearTimeout(revealTimeout)
    if (focusTimeout) window.clearTimeout(focusTimeout)
    if (parentElement.__urbanAirTourLayout === layout) {
      delete parentElement.__urbanAirTourLayout
    }
    const listeners = parentElement.__urbanAirTourListeners
    if (listeners) {
      document.removeEventListener("keydown", listeners.onKeydown)
      window.removeEventListener("resize", listeners.onResize)
      delete parentElement.__urbanAirTourListeners
    }
  }
}
"""


@st.cache_resource
def register_tour_overlay() -> ComponentRenderer:
    """Register and return the guided-tour spotlight component."""
    return st.components.v2.component(
        "urban_air_assistant_tour_overlay",
        html=_HTML,
        css=_CSS,
        js=_JS,
    )
