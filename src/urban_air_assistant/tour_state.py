"""Pure helpers for the optional Streamlit onboarding tour."""


def next_tour_step(step: int, total_steps: int) -> int:
    """Advance one step while keeping the result within the tour bounds."""
    if total_steps <= 0:
        return 0
    return min(max(step + 1, 0), total_steps - 1)


def prev_tour_step(step: int, total_steps: int) -> int:
    """Go back one step while keeping the result within the tour bounds."""
    if total_steps <= 0:
        return 0
    return min(max(step - 1, 0), total_steps - 1)


def open_tour_state() -> tuple[bool, int]:
    """Return the initial state for an opened tour."""
    return True, 0


def close_tour_state() -> tuple[bool, int]:
    """Return the reset state for a closed tour."""
    return False, 0
