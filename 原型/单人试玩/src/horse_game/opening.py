"""Shared opening-lane allowance for player plans and lightweight pacers."""

from .data import OPENING_SHIFT_LAST_ROUND, OPENING_SHIFT_PER_ROUND, OPENING_SHIFT_LANES_PER_GRID


def opening_shift_cost(steps):
    """Pay forward allowance before moving; this never creates a backward move."""
    return (steps + OPENING_SHIFT_LANES_PER_GRID - 1) // OPENING_SHIFT_LANES_PER_GRID


def setup_opening_shift(horse, first_bend="left"):
    direction = 1 if first_bend == "right" else -1
    distance = 11 - horse["lane"] if direction == 1 else horse["lane"] - 2
    horse.update(opening_shift_direction=direction, opening_shift_initial=max(0, distance),
                 opening_shift_remaining=max(0, distance))


def opening_shift_direction(horse):
    return 1 if horse.get("opening_shift_direction", -1) == 1 else -1


def opening_shift_max(horse, round_number, lane):
    if not 1 <= round_number <= OPENING_SHIFT_LAST_ROUND:
        return 0
    distance = 11 - lane if opening_shift_direction(horse) == 1 else lane - 2
    return max(0, min(OPENING_SHIFT_PER_ROUND, horse.get("opening_shift_remaining", 0), distance))


def expire_opening_shift(horses, round_number):
    if round_number >= OPENING_SHIFT_LAST_ROUND:
        for horse in horses.values():
            if "opening_shift_remaining" in horse:
                horse["opening_shift_remaining"] = 0
