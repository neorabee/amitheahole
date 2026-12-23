"""
ahole.py - deterministic "who is the A-hole?" scoring that blends quantitative
behaviour evidence with emotional/contextual evidence.

The verdict LLM still writes the final judgment, but this module gives it (and
the UI) a transparent, inspectable lean:

  behaviour  = weighted flags + soft signals + validated friction tones
  harm       = emotional impact when aggression targets vulnerability
  repair     = accountability / de-escalation credit (capped)
  initiation = who started the flagged exchange
  burden     = emotional hurt/vulnerability carried (context, not blame)

final total = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation
misconduct  = max(0, behaviour - min(2.0, 0.5 * repair))

Pure Python and model-free so it can be unit-tested directly.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

import tones

BLAME_THRESHOLD = 1.35
ESH_MIN = 1.35
ESH_RATIO = 0.45

FLAG_WEIGHTS: Dict[str, Dict[str, float]] = {
    "hostility": {
        "threat": 4.2,
        "severe_toxic": 3.8,
        "identity_hate": 4.0,
        "insult": 2.4,
        "toxic": 1.8,
        "obscene": 1.0,
        "aggressive": 1.8,
        "all_caps": 0.7,
        "repeated_insults": 1.4,
    },
    "manipulation": {
        "gaslighting": 3.2,
        "manipulation": 2.6,
        "unreasonable demand": 2.4,
    },
    "dismissal": {
        "dismissive": 1.6,
    },
}
SOFT_WEIGHTS = {"you_always_never": 0.35, "stonewalling": 0.7, "message_burst": 0.5}
SEVERITY_MULT = {"high": 1.15, "medium": 1.0, "low": 0.8, "none": 1.0}
REACTIVE_DISCOUNT = 0.55

RICH_FRICTION_WEIGHTS: Dict[str, float] = {
    "threatening": 1.8,
    "contemptuous": 1.6,
    "gaslighting": 1.5,
    "hostile": 1.4,
    "manipulative": 1.3,
    "controlling": 1.3,
    "guilt_tripping": 1.2,
    "condescending": 0.9,
    "pressuring": 0.9,
    "dismissive": 0.8,
    "stonewalling": 0.7,
    "passive_aggressive": 0.6,
    "critical": 0.6,
    "sarcastic": 0.5,
    "frustrated": 0.35,
    "annoyed": 0.25,
    "defensive": 0.15,
    "disappointed": 0.15,
}

HARM_TONES = {"hostile", "contemptuous", "threatening", "manipulative", "gaslighting",
              "controlling", "guilt_tripping", "condescending", "critical"}
SOFT_TONES = {"hurt", "vulnerable", "anxious", "disappointed"}

EDGE_EFFECTS = {
    "attack_on_vulnerability": ("harm", 1.2),
    "provocation": ("harm", 0.5),
    "boundary_pushback": ("harm", 0.6),
    "guilt_shift": ("harm", 0.8),
    "stonewalling": ("harm", 0.5),
    "escalation": ("harm", 0.2),
    "affection_after_conflict": ("harm", 0.15),
    "repair_attempt": ("repair", 0.9),
    "deescalation": ("repair", 0.45),
    "supportive_response": ("repair", 0.3),
}
EDGE_BEHAVIOR = {
    "boundary_pushback": 0.5,
    "guilt_shift": 0.6,
    "stonewalling": 0.6,
    "provocation": 0.25,
}


def _num(v: Any) -> float:
    try:
        return float(v or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _scores_of(msg: dict) -> Dict[str, float]:
    raw = msg.get("tone_scores")
    if isinstance(raw, dict) and raw:
        return {str(k): _num(v) for k, v in raw.items()}
    tones_list = msg.get("tones")
    if isinstance(tones_list, list):
        out: Dict[str, float] = {}
        for t in tones_list:
            if isinstance(t, dict) and t.get("label"):
                out[str(t["label"])] = _num(t.get("score"))
        return out
    return {}


def _speaker_order(messages: Sequence[dict], speakers: Optional[Sequence[str]]) -> List[str]:
    order: List[str] = []
    for sp in speakers or []:
        if sp and sp not in order:
            order.append(str(sp))
    for m in messages:
        sp = str(m.get("speaker") or "Unknown")
        if sp not in order:
            order.append(sp)
    if not order:
        order = ["Them", "You"]
    return order


def _resolve_asker(speakers: Sequence[str], asker: Optional[str]) -> str:
    if asker and asker in speakers:
        return asker
    if "You" in speakers:
        return "You"
    return speakers[-1] if speakers else "You"


def _flag_behavior(msg: dict) -> float:
    flags = set(msg.get("flags") or [])
    total = 0.0
    for weights in FLAG_WEIGHTS.values():
        vals = [weights[f] for f in flags if f in weights]
        if not vals:
            continue
        fullest = max(vals)
        extra = sum(vals) - fullest
        total += fullest + 0.25 * extra
    if msg.get("reactive"):
        total *= REACTIVE_DISCOUNT
    total *= SEVERITY_MULT.get(str(msg.get("severity") or "none"), 1.0)
    return total


def _soft_behavior(msg: dict) -> float:
    return sum(SOFT_WEIGHTS.get(f, 0.0) for f in set(msg.get("soft_signals") or []))


def _rich_behavior(scores: Dict[str, float]) -> float:
    raw = sum(scores.get(t, 0.0) * w for t, w in RICH_FRICTION_WEIGHTS.items())
    return min(2.2, raw * 0.6)


def _message_breakdown(msg: dict) -> dict:
    scores = _scores_of(msg)
    flag_b = _flag_behavior(msg)
    soft_b = _soft_behavior(msg)
    rich_b = _rich_behavior(scores)
    return {
        "behavior": round(flag_b + soft_b + rich_b, 3),
        "flag_behavior": round(flag_b, 3),
        "soft_behavior": round(soft_b, 3),
        "rich_behavior": round(rich_b, 3),
        "aggression": round(max((scores.get(t, 0.0) for t in HARM_TONES), default=0.0), 3),
        "vulnerability": round(max((scores.get(t, 0.0) for t in SOFT_TONES), default=0.0), 3),
        "accountability": round(max(scores.get("apologetic", 0.0), scores.get("accountable", 0.0) * 0.9), 3),
    }


def build_ahole_analysis(
    messages: Sequence[dict],
    speakers: Optional[Sequence[str]] = None,
    asker: Optional[str] = None,
    tone_network: Optional[dict] = None,
) -> dict:
    """Score both speakers and return a transparent verdict lean."""
    speaker_list = _speaker_order(messages, speakers)
    asker = _resolve_asker(speaker_list, asker)
    if not messages:
        return {
            "asker": asker,
            "likely_ahole": "Neither",
            "verdict_lean": "NAH",
            "confidence": 0.6,
            "scores": {},
            "reasons": ["No messages to score."],
            "formula": "final = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation",
            "math_read": "No messages.",
            "emotional_read": "No emotional signals.",
        }

    stats: Dict[str, dict] = {
        sp: {
            "behavior": 0.0,
            "behavior_flagged": 0.0,
            "harm": 0.0,
            "repair": 0.0,
            "repair_from_edges": 0.0,
            "initiation": 0.0,
            "emotional_burden": 0.0,
            "messages": 0,
            "flagged_messages": 0,
            "high_severity_messages": 0,
            "reactive_flagged_messages": 0,
            "soft_signal_messages": 0,
            "tone_counts": {},
            "contributions": [],
        }
        for sp in speaker_list
    }

    breaks: List[dict] = []
    for idx, msg in enumerate(messages):
        sp = str(msg.get("speaker") or "Unknown")
        st = stats.setdefault(sp, {
            "behavior": 0.0, "behavior_flagged": 0.0, "harm": 0.0, "repair": 0.0,
            "repair_from_edges": 0.0, "initiation": 0.0, "emotional_burden": 0.0,
            "messages": 0, "flagged_messages": 0, "high_severity_messages": 0,
            "reactive_flagged_messages": 0, "soft_signal_messages": 0,
            "tone_counts": {}, "contributions": [],
        })
        b = _message_breakdown(msg)
        breaks.append(b)
        st["messages"] += 1
        st["flagged_messages"] += bool(msg.get("flagged"))
        st["high_severity_messages"] += str(msg.get("severity")) == "high"
        st["reactive_flagged_messages"] += bool(msg.get("reactive") and msg.get("flagged"))
        st["soft_signal_messages"] += bool(msg.get("soft_signals"))
        st["behavior"] += b["behavior"]
        st["behavior_flagged"] += b["behavior"] if msg.get("flagged") else 0.0
        st["emotional_burden"] += b["vulnerability"]

        # Accountability / repair (bare "sorry" earns very little credit).
        repair = b["accountability"] * 1.3
        notes = ((msg.get("tone_context") or {}).get("notes")) or []
        if "bare_sorry_not_accountable" in notes:
            repair *= 0.15
        st["repair"] += repair

        # Harm: aggression weighted by how vulnerable the person on the receiving
        # end of the next reply is (plus direct flag weight).
        target = None
        if idx + 1 < len(messages) and messages[idx + 1].get("speaker") != sp:
            target = breaks[idx + 1] if idx + 1 < len(breaks) else None
        target_vuln = target["vulnerability"] if target else 0.0
        harm = b["aggression"] * (0.4 + 0.8 * min(1.0, target_vuln)) + b["flag_behavior"] * 0.12
        st["harm"] += harm

        for t in (msg.get("tones") or []):
            if isinstance(t, dict) and t.get("label"):
                st["tone_counts"][t["label"]] = st["tone_counts"].get(t["label"], 0) + 1

        if b["behavior"] > 0.5:
            st["contributions"].append({
                "id": msg.get("id"),
                "behavior": b["behavior"],
                "flagged": bool(msg.get("flagged")),
                "severity": msg.get("severity", "none"),
                "tone": msg.get("tone", "neutral"),
                "reactive": bool(msg.get("reactive")),
            })

    # Initiation: first flagged turn and first high-severity turn.
    first_flagged = next((m for m in messages if m.get("flagged")), None)
    if first_flagged:
        sp = str(first_flagged.get("speaker") or "Unknown")
        stats.setdefault(sp, {}).setdefault("initiation", 0.0)
        stats[sp]["initiation"] += 0.6
    first_high = next((m for m in messages if m.get("flagged") and m.get("severity") == "high"), None)
    if first_high:
        sp = str(first_high.get("speaker") or "Unknown")
        stats.setdefault(sp, {}).setdefault("initiation", 0.0)
        stats[sp]["initiation"] += 0.25

    # Context / emotional signal from the tone network.
    network = tone_network or {}
    edges = network.get("edges") or []
    seen_edges = set()
    attack_edges: List[dict] = []
    repair_edges: List[dict] = []
    for e in edges:
        if not isinstance(e, dict):
            continue
        key = (e.get("from_id"), e.get("to_id"), e.get("relation"))
        if key in seen_edges:
            continue
        seen_edges.add(key)
        rel = str(e.get("relation") or "")
        from_sp = str(e.get("from_speaker") or "Unknown")
        to_sp = str(e.get("to_speaker") or "Unknown")
        if from_sp not in stats or from_sp == to_sp:
            continue
        strength = _num(e.get("strength")) or 0.5
        effect = EDGE_EFFECTS.get(rel)
        if effect:
            kind, amount = effect
            val = amount * strength
            if kind == "harm":
                stats[from_sp]["harm"] += val
            else:
                stats[from_sp]["repair"] += val
                stats[from_sp]["repair_from_edges"] += val
            if rel == "attack_on_vulnerability":
                attack_edges.append(e)
            if kind == "repair":
                repair_edges.append(e)
        if rel in EDGE_BEHAVIOR:
            stats[from_sp]["behavior"] += EDGE_BEHAVIOR[rel] * strength

    # Escalation chains: blame whoever authored the first flagged message in
    # each chain, if any, not the person who was attacked first.
    id_to_msg = {m.get("id"): m for m in messages}
    for chain in network.get("escalation_chains") or []:
        ids = chain.get("message_ids") or []
        first_flag = next((id_to_msg[i] for i in ids if i in id_to_msg and id_to_msg[i].get("flagged")), None)
        if first_flag:
            sp = str(first_flag.get("speaker") or "Unknown")
            if sp in stats:
                stats[sp]["initiation"] += 0.3

    # Final combination.
    out_scores: Dict[str, dict] = {}
    for sp in speaker_list:
        st = stats.get(sp)
        if not st:
            continue
        repair = min(3.0, st["repair"])
        repair_credit = min(2.0, 0.5 * repair)
        misconduct = max(0.0, st["behavior"] - repair_credit)
        harm = max(0.0, st["harm"])
        initiation = max(0.0, st["initiation"])
        total = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation
        top_tones = sorted(st["tone_counts"].items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        out_scores[sp] = {
            "total": round(total, 3),
            "misconduct": round(misconduct, 3),
            "behavior": round(st["behavior"], 3),
            "harm": round(harm, 3),
            "repair": round(repair, 3),
            "repair_credit": round(repair_credit, 3),
            "initiation": round(initiation, 3),
            "emotional_burden": round(st["emotional_burden"], 3),
            "messages": st["messages"],
            "flagged_messages": st["flagged_messages"],
            "high_severity_messages": st["high_severity_messages"],
            "reactive_flagged_messages": st["reactive_flagged_messages"],
            "soft_signal_messages": st["soft_signal_messages"],
            "dominant_tones": [t for t, _ in top_tones],
            "contributions": st["contributions"][:6],
        }

    ordered = sorted(out_scores.items(), key=lambda kv: kv[1]["total"], reverse=True)
    if not ordered:
        top_sp, top_sc = speaker_list[0], {"total": 0.0, "misconduct": 0.0, "harm": 0.0, "initiation": 0.0, "repair": 0.0, "emotional_burden": 0.0}
        second_sp, second_sc = speaker_list[-1], top_sc
    else:
        top_sp, top_sc = ordered[0]
        second_sp, second_sc = ordered[1] if len(ordered) > 1 else (ordered[0][0], {"total": 0.0, "misconduct": 0.0, "harm": 0.0, "initiation": 0.0, "repair": 0.0, "emotional_burden": 0.0})
    top_total = _num(top_sc.get("total"))
    second_total = _num(second_sc.get("total"))
    ratio = second_total / top_total if top_total > 0 else 0.0

    if top_total < BLAME_THRESHOLD:
        verdict_lean = "NAH"
        likely = "Neither"
        confidence = min(0.9, max(0.55, 0.62 + 0.12 * (1.0 - top_total / max(BLAME_THRESHOLD, 0.01))))
    else:
        both_meaningfully_bad = (
            len(ordered) > 1
            and top_sp != second_sp
            and second_total >= ESH_MIN
            and ratio >= ESH_RATIO
            and (
                (top_sc.get("flagged_messages", 0) and second_sc.get("flagged_messages", 0))
                or second_total >= ESH_MIN * 1.35
            )
        )
        if both_meaningfully_bad:
            verdict_lean = "ESH"
            likely = "Both"
            confidence = min(0.88, max(0.55, 0.55 + 0.30 * min(1.0, ratio)))
        else:
            likely = top_sp
            verdict_lean = "YTA" if top_sp == asker else "NTA"
            margin = (top_total - second_total) / max(top_total, 0.01)
            confidence = min(0.96, max(0.52, 0.55 + 0.42 * margin))

    reasons = _build_reasons(
        messages, speaker_list, asker, stats, out_scores, likely, verdict_lean,
        attack_edges, repair_edges, top_sp, second_sp, ratio,
    )
    math_read = _math_read(speaker_list, out_scores, likely, verdict_lean)
    emotional_read = _emotional_read(speaker_list, out_scores, attack_edges, repair_edges)

    return {
        "asker": asker,
        "likely_ahole": likely,
        "verdict_lean": verdict_lean,
        "confidence": round(float(confidence), 3),
        "scores": out_scores,
        "reasons": reasons,
        "formula": "final = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation; misconduct = max(0, behavior - min(2.0, 0.5 * repair))",
        "math_read": math_read,
        "emotional_read": emotional_read,
    }


def _build_reasons(
    messages: Sequence[dict],
    speakers: Sequence[str],
    asker: str,
    stats: Dict[str, dict],
    scores: Dict[str, dict],
    likely: str,
    verdict_lean: str,
    attack_edges: Sequence[dict],
    repair_edges: Sequence[dict],
    top_sp: str,
    second_sp: str,
    ratio: float,
) -> List[str]:
    reasons: List[str] = []
    for sp in speakers:
        sc = scores.get(sp) or {}
        st = stats.get(sp) or {}
        if not sc:
            continue
        parts = []
        if sc.get("flagged_messages"):
            high = sc.get("high_severity_messages", 0)
            reactive = sc.get("reactive_flagged_messages", 0)
            frag = f"{sc['flagged_messages']} flagged message(s)"
            if high:
                frag += f", {high} high-severity"
            if reactive:
                frag += f", {reactive} reactive/self-defense"
            parts.append(frag)
        if sc.get("harm", 0) >= 0.6:
            parts.append(f"emotional harm {sc['harm']:.2f}")
        if sc.get("repair", 0) >= 0.25:
            parts.append(f"repair/accountability signal {sc['repair']:.2f}")
        if sc.get("initiation", 0) >= 0.3:
            parts.append("started the flagged exchange")
        if sc.get("emotional_burden", 0) >= 0.5:
            parts.append(f"carried hurt/vulnerability {sc['emotional_burden']:.2f} (impact, not blame)")
        if parts:
            reasons.append(f"{sp}: " + "; ".join(parts) + f" → total {sc.get('total', 0):.2f}.")

    if attack_edges:
        sp = attack_edges[0].get("from_speaker")
        to_sp = attack_edges[0].get("to_speaker")
        reasons.append(f"Emotional signal: {sp} attacked a vulnerable message from {to_sp} (#{attack_edges[0].get('from_id')} → #{attack_edges[0].get('to_id')}).")
    if repair_edges:
        sp = repair_edges[0].get("from_speaker")
        reasons.append(f"Repair signal: {sp} attempted to repair/de-escalate the exchange (#{repair_edges[0].get('from_id')} → #{repair_edges[0].get('to_id')}).")

    if verdict_lean == "NAH":
        reasons.append("Neither side's behaviour clears the blame threshold; this reads as neutral, playful, or a misunderstanding.")
    elif verdict_lean == "ESH":
        reasons.append(f"Both speakers have meaningful culpability ({top_sp}={scores.get(top_sp, {}).get('total', 0):.2f}, {second_sp}={scores.get(second_sp, {}).get('total', 0):.2f}; ratio {ratio:.2f}).")
    elif likely and likely != "Neither":
        reasons.append(f"{likely} carries the heavier combined behaviour + emotional-impact score; verdict lean = {verdict_lean} against uploader {asker}.")
    return reasons


def _math_read(speakers: Sequence[str], scores: Dict[str, dict], likely: str, verdict_lean: str) -> str:
    bits = []
    for sp in speakers:
        sc = scores.get(sp) or {}
        bits.append(
            f"{sp}: total {sc.get('total', 0):.2f} = 0.68×misconduct {sc.get('misconduct', 0):.2f} "
            f"+ 0.24×harm {sc.get('harm', 0):.2f} + 0.08×initiation {sc.get('initiation', 0):.2f}"
            f" (repair credit {sc.get('repair_credit', 0):.2f})"
        )
    return "; ".join(bits) + f" → lean {verdict_lean} ({likely})."


def _emotional_read(
    speakers: Sequence[str],
    scores: Dict[str, dict],
    attack_edges: Sequence[dict],
    repair_edges: Sequence[dict],
) -> str:
    pieces = []
    if attack_edges:
        e = attack_edges[0]
        pieces.append(f"{e.get('from_speaker')} aimed hostility at a vulnerable message from {e.get('to_speaker')}")
    trick = max(
        speakers,
        key=lambda sp: (scores.get(sp, {}) or {}).get("harm", 0.0),
        default=None,
    )
    if trick:
        pieces.append(f"{trick} caused the larger emotional harm ({scores.get(trick, {}).get('harm', 0):.2f})")
    if repair_edges:
        r = repair_edges[0]
        pieces.append(f"{r.get('from_speaker')} made a repair/de-escalation move")
    else:
        pieces.append("no clear repair move after friction")
    burden = max(speakers, key=lambda sp: (scores.get(sp, {}) or {}).get("emotional_burden", 0.0), default=None)
    if burden and (scores.get(burden, {}).get("emotional_burden", 0) >= 0.5):
        pieces.append(f"{burden} showed the most hurt/vulnerability, which is weighed as impact rather than misconduct")
    text = "; ".join(pieces)
    return (text[0].upper() + text[1:] if text else "") + "."
