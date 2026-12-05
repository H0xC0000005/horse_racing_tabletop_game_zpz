"""Stable race labels shared by action logs and telemetry."""

import re


def horse_number(horse):
    """Match the board's number for player IDs of the form pN."""
    match = re.fullmatch(r"p([0-9]+)", str(horse.get("id", "")))
    return int(match[1]) if match else None


def horse_label(horse):
    """Name the human runner or attach the NPC's permanent number."""
    name = str(horse.get("name") or horse.get("id") or "竞马")
    if horse.get("human") or horse.get("id") == "p0":
        return f"你 · {name}"
    number = horse_number(horse)
    return f"{number}号 · {name}" if number is not None else name
