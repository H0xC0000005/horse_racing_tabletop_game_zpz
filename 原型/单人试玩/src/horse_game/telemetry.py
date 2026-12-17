"""Append-only local records of actual play and preview requests."""

from datetime import datetime, timezone
import json
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .data import (CARDS, CURVE_HIT_LOSS, EVENTS, INDEPENDENT_ROOT_MAX_BONUS,
                   INDEPENDENT_ROOT_RATE, LANE_DAMAGE_COST, OPENING_SHIFT_LAST_ROUND,
                   OPENING_SHIFT_PER_ROUND, OPENING_SHIFT_LANES_PER_GRID, OVERFLOW_DAMAGE, PACER_FINAL_BONUS, PACER_MAX_SPEED,
                   PACER_SPEED_RANGE, RACE_MEETING, ROLES, SKILL_DRAFT_POOL,
                   SKILL_DRAFT_ROUNDS, TRACK)
from .pacer import (MID_PACE_RULE, OPENING_PACE_BONUS, PACER_PHASE_DELTAS,
                    PACER_STAGE_STARTS, PACER_TACTICS, SPRINT_PREPARATION_RULE)
from .labels import horse_label, horse_number


LOG_DIR = Path(__file__).resolve().parents[2] / "试玩日志"


def _state(snapshot):
    if snapshot is None:
        return {}
    return snapshot.get("current", {}).get("state", {})


def _human(state):
    return state.get("horses", {}).get(state.get("human_id", "p0"), {})


def _summary(state):
    horses = {}
    for pid, horse in state.get("horses", {}).items():
        stamina = horse.get("stamina", 0)
        guts = horse.get("guts", 0)
        tolerance = horse.get("tolerance", ())
        horses[pid] = {
            "name": horse.get("name"), "role": horse.get("role"),
            "number": horse_number(horse), "label": horse_label(horse),
            "style": horse.get("style"),
            "x": horse.get("x"), "lane": horse.get("lane"), "q": horse.get("q"),
            "stamina_used": stamina, "stamina_remaining": horse.get("stamina_max", 0) - stamina,
            "guts_used": guts, "guts_remaining": horse.get("guts_max", 0) - guts,
            "tolerance_remaining": sum(item["capacity"] - item["used"] for item in tolerance),
            "mud": horse.get("mud", False), "acted": horse.get("acted", False),
            "hand_count": len(horse.get("hand", ())), "deck_count": len(horse.get("deck", ())),
            "covered_count": len(state.get("covered", {}).get(pid, ())),
            "discard_count": len(horse.get("discard", ())),
            "removed_count": len(horse.get("removed", ())),
            "opening_shift_initial": horse.get("opening_shift_initial", 0),
            "opening_shift_remaining": horse.get("opening_shift_remaining", 0),
            "unique_voucher_used": (horse.get("unique_voucher") or {}).get("used"),
            "base_deck_size": horse.get("base_deck_size", 0 if horse.get("pacer") else 35),
        }
    return {"round": state.get("round"), "phase": state.get("phase"), "horses": horses}


def _card_index(state):
    index = {}
    groups = list(state.get("covered", {}).values())
    for horse in state.get("horses", {}).values():
        groups.extend(horse.get(zone, ()) for zone in ("hand", "deck", "discard", "removed"))
        groups.append([entry["card"] for entry in horse.get("tolerance", ())])
    for group in groups:
        for card in group:
            uid = card["uid"]
            card_id = card["card_id"]
            index.setdefault(uid, {
                "uid": uid, "card_id": card_id,
                "name": CARDS.get(card_id, {}).get("name", card_id),
            })
    return index


def _selected_cards(payload, before):
    if not isinstance(payload, dict):
        return []
    action = payload.get("action")
    selected = []
    cards = payload.get("cards")
    if isinstance(cards, list):
        purpose = action if isinstance(action, str) else "cards"
        selected.extend((uid, purpose) for uid in cards)
    plan = payload.get("plan")
    if isinstance(plan, dict):
        execute = plan.get("execute")
        if isinstance(execute, list):
            selected.extend((uid, "execute") for uid in execute)
        targets = plan.get("targets")
        if isinstance(targets, dict):
            selected.extend(
                (target.get("card_uid"), "skill_target") for target in targets.values()
                if isinstance(target, dict)
            )
    if action == "voucher":
        selected.append((payload.get("target_uid"), "voucher_target"))
    if not selected:
        return []
    index = _card_index(before)
    return [
        {**index.get(uid, {"uid": uid}), "purpose": purpose}
        for uid, purpose in selected if isinstance(uid, str) and uid
    ]


def _selection_notes(payload, before, after):
    """Name the event or voucher without requiring a reader to decode UIDs."""
    if not isinstance(payload, dict):
        return None
    action = payload.get("action")
    if action == "train":
        event = before.get("training_events", {}).get(before.get("human_id", "p0"))
        if event is not None:
            vouchers = _human(after).get("vouchers", ())
            option = next((v for v in vouchers if v.get("event_id") == event["id"]), None)
            return {
                "event": event["name"], "choice": payload.get("choice"),
                "option": option.get("label") if option else None,
                "skill": option.get("skill_id") if option else payload.get("skill_id"),
            }
    elif action == "draft_skill" or (action == "debug_autoplay" and before.get("phase") == "skill_draft"):
        draft = before.get("skill_draft", {})
        next_selected = after.get("skill_draft", {}).get("selected", [])
        previous_selected = draft.get("selected", [])
        picked = next_selected[-1] if len(next_selected) == len(previous_selected) + 1 else None
        return {
            "kind": "skill_draft", "step": draft.get("step"),
            "offered": [{"card_id": cid, "name": CARDS[cid]["name"]} for cid in draft.get("choices", ())],
            "skill": picked, "requested_skill": payload.get("skill_id"),
            "selected_after": list(next_selected),
        }
    elif action == "redeem_unique" or (action == "debug_autoplay" and before.get("phase") == "plan"
                                       and (_human(before).get("unique_voucher") or {}).get("used") is False):
        old = _human(before).get("unique_voucher") or {}
        new = _human(after).get("unique_voucher") or {}
        redeemed = old.get("used") is False and new.get("used") is True
        return {"kind": "unique_voucher", "skill": old.get("card_id"),
                "redeemed": redeemed, "card_uid": new.get("card_uid") if redeemed else None,
                "destination": "shuffled_draw_pile" if redeemed else None}
    elif action == "voucher":
        for voucher in _human(before).get("vouchers", ()):
            if voucher["id"] == payload.get("voucher_id"):
                return {"event": voucher.get("event_name"), "option": voucher.get("label")}
    return None


def _result_details(action, result, before, after):
    if not isinstance(result, dict):
        result = {}
    details = {key: result[key] for key in ("preview", "actual", "rolls", "log") if key in result}
    if action == "commit" or (action == "debug_autoplay" and before.get("phase") == "plan"):
        new_result = after.get("last_result")
        if new_result:
            for key in ("preview", "actual", "rolls", "log"):
                if key in new_result:
                    details.setdefault(key, new_result[key])
    new_field = after.get("field_result")
    if new_field is not None and new_field != before.get("field_result"):
        details["field"] = new_field
    return details


def _log_difference(before, after):
    previous, current = before.get("log", ()), after.get("log", ())
    common = 0
    for earlier, later in zip(previous, current):
        if earlier != later:
            break
        common += 1
    return list(current[common:]), len(previous) - common


def _utc_time():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _write_line(stream, entry):
    stream.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")


class Recorder:
    """Own one JSONL stream per started match. Snapshot and append failures raise to the caller."""

    def __init__(self, root_path=None, balance_version=None):
        self.root_path = Path(root_path) if root_path is not None else LOG_DIR
        self.balance_version = balance_version
        self.role_catalog = None  # Optional lookup for alternate decks at the start of a game.
        self._path = None
        self._events = 0
        self._lock = RLock()

    def _metadata(self, before, after):
        return {
            "seed": after.get("seed", before.get("seed")),
            "role": _human(after).get("role") or _human(before).get("role"),
            "balance_version": after.get("balance_version") or self.balance_version or "v0.1",
            "meeting": after.get("meeting") or before.get("meeting") or RACE_MEETING,
        }

    def _start(self, snapshot, metadata):
        self.root_path.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.root_path / f"race-{timestamp}-{uuid4().hex[:10]}.jsonl"
        entry = {
            "event": "start", "seq": 1, "time": _utc_time(), **metadata,
            "previous_file": self._path.name if self._path else None,
            "snapshot": snapshot,
            "rules": {"cards": CARDS, "roles": self.role_catalog() if self.role_catalog else ROLES,
                      "track": TRACK, "training_events": EVENTS,
                      "overflow": {"hit_faces": [4, 5, 6], "damage_per_hit": OVERFLOW_DAMAGE,
                                   "lane_action_cost": LANE_DAMAGE_COST, "order": "reverse_route",
                                   "carry_remainder": True},
                      "recover_other_card_decay": "per_other_executed_card_before_clipping_self_excluded",
                      "recovery_movement": "stationary_no_rear_clearance_or_push",
                      "skill_position_checks": "round_start_snapshot",
                      "movement_collision_checks": "current_positions",
                      "root_target_checks": "round_start_geometry_with_live_acted_reference_and_guts",
                      "draft_saving": {"target": "closest_same_lane_at_round_start", "max_gap": 4,
                                       "gap_measure": "nose_to_nose", "min_nose_gap": 2, "max_empty_cells": 2,
                                       "requires_source_acted": False, "requires_matching_end": False,
                                       "requires_ordinary_speed": True, "requires_no_lane_change": True,
                                       "exclusive_with_roots": True,
                                       "base_discount": "B(n-f,k-f)-B(n-f-1,k-f-1)_when_k>f",
                                       "card_dice_discount": 1, "discounts_environment_dice": False},
                      "log_horse_identity": "stable_p_number_matches_board_human_label_you",
                      "opening_shift": {"last_round": OPENING_SHIFT_LAST_ROUND,
                                        "max_per_round": OPENING_SHIFT_PER_ROUND,
                                        "left_budget": "max(0,gate_lane-2)", "right_budget": "max(0,11-gate_lane)",
                                        "placement": "after_all_normal_actions", "pacers_participate": True,
                                        "lanes_per_forward_cost": OPENING_SHIFT_LANES_PER_GRID,
                                        "cost_rounding": "ceil", "cost_timing": "deduct_forward_allowance_before_route",
                                        "refund_on_overflow_cancellation": False},
                      "independent_root": {"rounds": [15, 16, 17, 18], "cost_per_grid": INDEPENDENT_ROOT_RATE,
                                           "max_bonus": INDEPENDENT_ROOT_MAX_BONUS},
                      "unique_acquisition": "voucher_shuffles_into_draw_pile_not_instant",
                      "skill_draft": {"rounds": SKILL_DRAFT_ROUNDS, "choices_per_round": 2,
                                      "pool": list(SKILL_DRAFT_POOL), "repeat_offers": False,
                                      "entry": "after_training_before_opening_hand",
                                      "supply": "one_copy_per_skill_separate_from_event_stock",
                                      "pacers_participate": False},
                      "pacer_tactics": PACER_TACTICS, "pacer_stage_starts": PACER_STAGE_STARTS,
                      "pacer_opening_bonus": OPENING_PACE_BONUS,
                      "pacer_phase_deltas": PACER_PHASE_DELTAS,
                      "pacer_effective_baseline": "stage_or_finish + opening_bonus + style_phase_delta",
                      "pacer_mid_pace": MID_PACE_RULE,
                      "pacer_sprint_preparation": SPRINT_PREPARATION_RULE,
                      "pacer_tactic_variation": [-1, 0, 1],
                      "pacer_tactic_normal_cap": "round_base + 1",
                      "pacer_legacy_fields_only_without_style": True,
                      "curve_hit_loss": CURVE_HIT_LOSS,
                      "curve_band_width": 2, "curve_shared_prefix": True,
                      "pacer_speed_range": PACER_SPEED_RANGE,
                      "pacer_final_bonus": PACER_FINAL_BONUS, "pacer_max_speed": PACER_MAX_SPEED},
        }
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            _write_line(stream, entry)
        self._path = path
        self._events = 0

    def record(self, action_payload, before_export, after_export, result=None, error=None):
        """Record one request in request order, including previews and rejected requests."""
        with self._lock:
            before, after = _state(before_export), _state(after_export)
            if isinstance(action_payload, dict):
                action = action_payload.get("action")
                if not isinstance(action, str):
                    action = None
                raw_payload = {key: value for key, value in action_payload.items() if key != "snapshot"}
            else:
                action, raw_payload = None, action_payload
            successful_start = action == "new_game" and error is None
            metadata = self._metadata(before, after)
            if self._path is None or successful_start:
                self._start(before_export, metadata)

            logs, removed = _log_difference(before, after)
            if successful_start:
                logs = list(after.get("log", ()))
            entry = {
                "event": "action", "seq": self._events + 2, "time": _utc_time(), **metadata,
                "action": action, "payload": raw_payload, "ok": error is None,
                "error": None if error is None else str(error),
                "before": _summary(before), "after": _summary(after),
                "cards": _selected_cards(action_payload, before),
                "selection": _selection_notes(action_payload, before, after),
                "result": _result_details(action if error is None else None, result, before, after),
                "game_log_added": logs, "game_log_removed": removed,
            }
            if error is not None:
                entry["error_type"] = type(error).__name__
            if action != "preview":
                entry.update(before_export=before_export, after_export=after_export)
            with self._path.open("a", encoding="utf-8", newline="\n") as stream:
                _write_line(stream, entry)
            self._events += 1

    def status(self):
        with self._lock:
            return {
                "file": self._path.name if self._path else None,
                "events": self._events,
                "available": self._path is not None and self._path.is_file(),
            }

    def export_text(self):
        with self._lock:
            return self._path.read_text(encoding="utf-8") if self._path else ""
