"""
verdict.py - LLM verdict generator for reconstructed + classified chat conversations.

Talks to any OpenAI-compatible `/v1/chat/completions` endpoint configured via `.env`
(defaults to local llama.cpp server running Tesslate OmniCoder-9B at 127.0.0.1:8080).

Produces strict Pydantic-validated JSON:
  {
    "verdict": "NTA" | "YTA" | "ESH" | "NAH",
    "explanation": str,
    "problematic_messages": [{"id": int, "speaker": str, "reason": str}, ...],
    "perspectives": {speaker_name: str, ...}
  }
"""
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence

from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator

load_dotenv(Path(__file__).resolve().parent / ".env")

ALLOWED_VERDICTS = ("NTA", "YTA", "ESH", "NAH")

SYSTEM_PROMPT = """You are a rigorous, impartial conflict analyst judging an "Am I the A-hole?" (AITA) submission built from chat screenshots. Your job is to work out who actually behaved badly, not who sounds angrier, who is more polite, or who submitted the screenshots.

VERDICTS
- "NTA": The other party is primarily wrong. The uploader acted reasonably, set a fair boundary, or pushed back in proportion to what was done to them.
- "YTA": The uploader is primarily wrong. This includes calm wrongdoing: breaking a promise or flaking last-minute after someone relied on them, leaking private information, snooping, controlling demands, guilt-tripping, gaslighting, minimizing harm they caused, or refusing accountability.
- "ESH": BOTH sides did something genuinely unacceptable (insults, contempt, threats to expose or harm, manipulation, crossing serious boundaries). If both sides trade insults or threats, choose ESH even if one side started it or the other reacted. Calm self-defense, hurt, or firm pushback WITHOUT insults or threats is NOT ESH.
- "NAH": Neither side is meaningfully wrong: an honest misunderstanding, playful teasing, or a disagreement handled respectfully by both.

HOW TO JUDGE (work through these silently before writing the JSON)
1. Timeline: identify the underlying issue, who acted first, and what each person could reasonably expect (a promise, a plan, an agreement, a request for privacy).
2. Behaviors: for each speaker, list the concrete things they did, based on the actual message text. Judge actions and their impact, not vibes or formatting (ALL CAPS, emojis, short replies).
3. Proportionality: compare each reaction to what provoked it. A harsh reply to a real wrong is less serious than an unprovoked attack, but insults and threats are still wrong.
4. Accountability: note who acknowledged their impact, who deflected, minimized, blamed the other person, or walked away from a problem they caused.
5. Role-swap test: imagine the same messages with the two speakers' names swapped. If your verdict would change, you are biased toward one side. Fix it.
6. Pick the verdict from the evidence, then check that the nearest alternative verdict is clearly worse.

SEVERITY GUIDE
- Serious: threats, doxxing or exposing someone, slurs, controlling or coercive demands, gaslighting, betraying a confidence, breaking a commitment someone relied on, sustained contempt.
- Moderate: name-calling, sarcasm meant to demean, guilt-tripping, dismissiveness, stonewalling, blaming the victim, refusing accountability.
- Not wrongdoing: venting, bluntness, stating facts or reminding someone of a promise, a firm boundary, justified frustration, swearing at a situation ("oh crap", "damn"), playful teasing, asking for space calmly.

Rules:
1. Do NOT default to siding with the uploader, and do NOT default to blaming them to look balanced. Follow the evidence.
2. Classifier tags, tone hints (including slang/emoji-aware tone labels and tone-flow relations such as escalation, repair_attempt, attack_on_vulnerability, boundary_pushback), and the A-hole mechanism hint (a transparent behaviour + emotional-impact score) are automated hints that can misread factual complaints and miss calm wrongdoing. ALWAYS verify against the actual message text. Never mention the classifier, its tags, or the mechanism in your output.
3. Judge substance and accountability over tone. A polite message can still be the wrongdoing, and an angry message can still be a fair response. Absence of insults does not mean innocence, and presence of strong language does not mean guilt.
4. Relationship and banter context matters. A close_friendly / friendly_banter context hint can explain why profanity, crude jokes, shock-humour, or copy-paste chain messages between affectionate friends (e.g. "send this to 0 of your sluttiest pilgrim") are playful rather than abusive or controlling. When two people share established mutual warmth and there is no boundary, expressed hurt, coercion, credible threat, or targeted degradation, do NOT treat crude humor, sexual jokes, profanity, or copypasta as serious wrongdoing. Do not excuse real threats, demeaning slurs, controlling demands, or attacks on vulnerability just because the relationship is otherwise warm.
5. Only judge what the screenshots show. The conversation may be partial. Do not invent motives, history, or facts that are not in the text. If a message looks garbled or cut off, do not build a verdict on it.
6. A single mild retort or one sarcastic remark is not an "insult" for ESH purposes. ESH needs genuinely unacceptable conduct from both sides.
7. In `problematic_messages`, include ONLY message IDs that exist in the conversation, and only messages that themselves contain the problematic behavior. Use the speaker name exactly as given. List at most the 6 most important, in ascending ID order. Each `reason` is one sentence naming the specific behavior (for example "breaks a promise the other person planned around"), not a vague label like "rude". Use [] for NAH or when nothing is genuinely problematic.
8. The `explanation` is 2-4 sentences. Cite message IDs like #4, name the specific behaviors that decided the verdict, and say why the verdict is not the nearest alternative. No advice, no moralizing, no hedging filler.
9. `perspectives` has exactly one entry per speaker, keyed by the speaker names exactly as given. Each is 1-2 sentences in the third person using the speaker's name (never "you" or "they"), stating what that person wanted or felt and, where relevant, where they went wrong. Treat both speakers with equal fairness and detail.
10. Output valid JSON ONLY: no markdown fences, no text before or after, no extra keys."""


class VerdictError(RuntimeError):
    """Base error for verdict generation failures."""


class VerdictConnectionError(VerdictError):
    """Raised when the LLM endpoint cannot be reached."""


class VerdictTimeoutError(VerdictError):
    """Raised when the LLM request times out."""


class VerdictRateLimitError(VerdictError):
    """Raised when the LLM provider rate-limits after retries."""


class VerdictGenerationError(VerdictError):
    """Raised when the LLM returns invalid JSON/schema after retry."""


class ProblematicMessage(BaseModel):
    id: int
    speaker: str = ""
    reason: str = Field(..., min_length=3)

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("reason must not be empty")
        return v


class VerdictResult(BaseModel):
    verdict: Literal["NTA", "YTA", "ESH", "NAH"]
    explanation: str = Field(..., min_length=20)
    problematic_messages: List[ProblematicMessage] = Field(default_factory=list)
    perspectives: Dict[str, str]

    @field_validator("explanation")
    @classmethod
    def _clean_explanation(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 20:
            raise ValueError("explanation must be at least 20 characters")
        return v

    @field_validator("problematic_messages")
    @classmethod
    def _validate_message_ids(
        cls, items: List[ProblematicMessage], info: ValidationInfo
    ) -> List[ProblematicMessage]:
        ctx = info.context or {}
        id_to_speaker: Dict[int, str] = ctx.get("id_to_speaker") or {}
        if not id_to_speaker:
            return items

        seen = set()
        validated: List[ProblematicMessage] = []
        for item in items:
            if item.id not in id_to_speaker:
                raise ValueError(f"problematic_messages references unknown message id {item.id}")
            if item.id in seen:
                continue
            seen.add(item.id)
            item.speaker = id_to_speaker[item.id]
            validated.append(item)
        return validated

    @field_validator("perspectives")
    @classmethod
    def _validate_perspectives(
        cls, value: Dict[str, str], info: ValidationInfo
    ) -> Dict[str, str]:
        ctx = info.context or {}
        speakers: List[str] = ctx.get("speakers") or []
        cleaned = {k.strip(): str(v).strip() for k, v in value.items() if str(v).strip()}
        if not speakers:
            if not cleaned:
                raise ValueError("perspectives must not be empty")
            return cleaned

        lower_map = {k.lower(): v for k, v in cleaned.items()}
        normalized: Dict[str, str] = {}
        missing: List[str] = []
        for sp in speakers:
            text = cleaned.get(sp) or lower_map.get(sp.lower(), "")
            if len(text) < 5:
                missing.append(sp)
            else:
                normalized[sp] = text
        if missing:
            raise ValueError(f"perspectives missing valid entries for: {', '.join(missing)}")
        return normalized


def _get_config() -> dict:
    return {
        "base_url": os.getenv("LLM_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/"),
        "model": os.getenv("LLM_MODEL", "omnicoder-9b"),
        "api_key": os.getenv("LLM_API_KEY", "local"),
        "timeout": float(os.getenv("LLM_TIMEOUT", "240")),
        "max_tokens": int(os.getenv("LLM_MAX_TOKENS", "650")),
        "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
        "max_retries": int(os.getenv("LLM_MAX_RETRIES", "2")),
        # Local llama.cpp reasoning models (e.g. OmniCoder-9B) spend the whole
        # max_tokens budget on hidden reasoning unless thinking is turned off,
        # returning empty content and taking minutes. Default: disable for local
        # llama-server; set LLM_ENABLE_THINKING=1 to opt back in.
        "enable_thinking": os.getenv("LLM_ENABLE_THINKING", "").strip().lower(),
    }


def _disable_thinking(cfg: dict) -> bool:
    """Whether to pass chat_template_kwargs={"enable_thinking": False}."""
    pref = cfg.get("enable_thinking", "")
    if pref in ("1", "true", "yes", "on"):
        return False
    if pref in ("0", "false", "no", "off"):
        return True
    # auto: only for a local/self-hosted server (hosted APIs may reject extra fields)
    host = cfg.get("base_url", "")
    return "127.0.0.1" in host or "localhost" in host or "[::1]" in host


def _resolve_speakers(
    conversation: Sequence[dict],
    speakers: Optional[Sequence[str]],
    uploader: Optional[str],
) -> tuple[List[str], str]:
    derived = list(dict.fromkeys(m.get("speaker", "Unknown") for m in conversation if m.get("speaker")))
    speaker_list = list(dict.fromkeys(speakers or derived))
    if not speaker_list:
        speaker_list = ["Them", "You"]

    if uploader and uploader in speaker_list:
        asker = uploader
    elif "You" in speaker_list:
        asker = "You"
    elif len(speaker_list) >= 2:
        asker = speaker_list[-1]
    else:
        asker = speaker_list[0]
    return speaker_list, asker


def _build_json_schema(speakers: Sequence[str]) -> dict:
    perspective_props = {sp: {"type": "string"} for sp in speakers}
    return {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": list(ALLOWED_VERDICTS)},
            "explanation": {"type": "string"},
            "problematic_messages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "speaker": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                    "required": ["id", "speaker", "reason"],
                    "additionalProperties": False,
                },
            },
            "perspectives": {
                "type": "object",
                "properties": perspective_props,
                "required": list(speakers),
                "additionalProperties": False,
            },
        },
        "required": ["verdict", "explanation", "problematic_messages", "perspectives"],
        "additionalProperties": False,
    }


def _format_user_prompt(
    conversation: Sequence[dict],
    classification: dict,
    speakers: Sequence[str],
    asker: str,
) -> str:
    cls_by_id = {m["id"]: m for m in classification.get("messages", [])}
    lines: List[str] = []
    for idx, msg in enumerate(conversation, start=1):
        msg_id = msg.get("id", idx)
        speaker = msg.get("speaker", "Unknown")
        text = str(msg.get("text", "")).strip()
        c = cls_by_id.get(msg_id, {})
        meta_parts = []
        tone = c.get("tone")
        sev = c.get("severity")
        if tone and (tone != "neutral" or (sev and sev != "none")):
            meta_parts.append(f"tone={tone}/{sev}")
        rich = c.get("tones") or []
        if isinstance(rich, list) and rich:
            rich_parts = []
            for item in rich[:3]:
                if not isinstance(item, dict):
                    continue
                lbl = item.get("label")
                if not lbl or lbl == tone:
                    continue
                score = item.get("score")
                rich_parts.append(f"{lbl}({score})" if isinstance(score, (int, float)) else str(lbl))
            if rich_parts:
                meta_parts.append(f"rich={','.join(rich_parts)}")
                whys = [
                    f"{item.get('label')}: {item.get('why')}"
                    for item in rich[:2]
                    if isinstance(item, dict) and item.get("why")
                ]
                if whys:
                    meta_parts.append(f"why[{'; '.join(whys)}]")
        intensity = c.get("tone_intensity")
        if isinstance(intensity, (int, float)) and intensity >= 0.65:
            meta_parts.append(f"intensity={intensity}")
        ctx_notes = ((c.get("tone_context") or {}).get("notes")) or []
        if ctx_notes:
            meta_parts.append(f"tone_ctx={','.join(ctx_notes[:2])}")
        if c.get("flags"):
            meta_parts.append(f"flags={', '.join(c['flags'])}")
        if c.get("soft_signals"):
            meta_parts.append(f"soft={', '.join(c['soft_signals'])}")
        if c.get("reactive"):
            meta_parts.append("reactive=true")
        meta = f" [{' '.join(meta_parts)}]" if meta_parts else ""
        lines.append(f"[{msg_id}] {speaker}{meta}: {text}")

    other_speakers = [s for s in speakers if s != asker]
    other_desc = ", ".join(other_speakers) if other_speakers else "the other person"

    esc = classification.get("escalation")
    esc_text = (
        f"{esc['first_flagged_speaker']} (#{esc['first_flagged_message_id']})"
        if esc
        else "None"
    )

    network = classification.get("tone_network") or {}
    network_summary = network.get("summary") if isinstance(network, dict) else ""
    relation_counts = network.get("relation_counts") if isinstance(network, dict) else None
    relation_text = ""
    if isinstance(relation_counts, dict) and relation_counts:
        top_relations = sorted(relation_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]
        relation_text = "; relations: " + ", ".join(f"{k}={v}" for k, v in top_relations)

    speaker_keys = ", ".join(f'"{sp}"' for sp in speakers)
    parts = [
        f'Uploader (asking "Am I the A-hole?"): "{asker}". Other party: "{other_desc}".',
        "",
        "Conversation:",
        "\n".join(lines),
        "",
        f"Classifier hints (verify against text): {classification.get('summary', 'N/A')} First escalation: {esc_text}.",
    ]
    conv_ctx = classification.get("conversation_context")
    if isinstance(conv_ctx, dict) and conv_ctx.get("summary"):
        parts.append(
            "Relationship/banter context hint (verify against text): "
            f"relationship={conv_ctx.get('relationship', 'neutral')}; {conv_ctx.get('summary')}"
        )
    if network_summary or relation_text:
        parts.append(f"Tone network hint (context/slang/emoji-aware; verify against text): {network_summary}{relation_text}")
    mech = classification.get("ahole")
    if isinstance(mech, dict) and mech.get("verdict_lean"):
        scores = mech.get("scores") or {}
        score_bits = ", ".join(
            f"{sp}={sc.get('total')}" for sp, sc in scores.items() if isinstance(sc, dict)
        )
        mech_text = (
            f"likely={mech.get('likely_ahole')} lean={mech.get('verdict_lean')} "
            f"confidence={mech.get('confidence')}"
        )
        if score_bits:
            mech_text += f"; totals: {score_bits}"
        if mech.get("emotional_read"):
            mech_text += f"; emotional: {mech['emotional_read']}"
        if mech.get("reasons"):
            mech_text += "; " + " ".join(str(r) for r in mech["reasons"][:3])
        parts.append(f"A-hole mechanism hint (behaviour math + emotional context; verify against text): {mech_text}")
    parts.append(f"Return JSON with verdict, explanation, problematic_messages, and perspectives ({speaker_keys}).")
    return "\n".join(parts)


def _strip_json_wrappers(raw: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return text


def _call_chat_completion(
    messages: List[dict],
    schema: dict,
    cfg: dict,
    temperature: Optional[float] = None,
) -> str:
    url = f"{cfg['base_url']}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"] and cfg["api_key"] != "local":
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    response_format: Optional[dict] = {
        "type": "json_schema",
        "json_schema": {
            "name": "aita_verdict",
            "strict": True,
            "schema": schema,
        },
    }
    max_attempts = max(1, cfg["max_retries"] + 1)
    disable_thinking = _disable_thinking(cfg)

    for attempt in range(max_attempts):
        payload: Dict[str, Any] = {
            "model": cfg["model"],
            "messages": messages,
            "temperature": cfg["temperature"] if temperature is None else temperature,
            "max_tokens": cfg["max_tokens"],
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if disable_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            choices = data.get("choices") or []
            if not choices:
                raise VerdictGenerationError(f"LLM returned no choices: {data}")
            content = choices[0].get("message", {}).get("content", "")
            if not content:
                reasoning = choices[0].get("message", {}).get("reasoning_content") or ""
                if reasoning:
                    raise VerdictGenerationError(
                        "LLM returned only hidden reasoning and no message content "
                        "(thinking mode likely consumed max_tokens). "
                        "Set LLM_ENABLE_THINKING=0 or increase LLM_MAX_TOKENS."
                    )
                raise VerdictGenerationError("LLM returned empty message content.")
            return content
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
            # Some servers reject chat_template_kwargs; retry without it.
            if exc.code in (400, 422) and "chat_template_kwargs" in err_body and disable_thinking:
                disable_thinking = False
                continue
            # Some hosted OpenAI-compatible providers reject strict json_schema; fall back to json_object.
            if exc.code in (400, 422) and response_format is not None and (
                "response_format" in err_body or "json_schema" in err_body
            ):
                response_format = (
                    {"type": "json_object"}
                    if response_format.get("type") == "json_schema"
                    else None
                )
                continue
            retryable = exc.code in (429, 502, 503, 504)
            if retryable and attempt < max_attempts - 1:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                delay = min(10.0, float(retry_after)) if retry_after and retry_after.isdigit() else min(8.0, 1.5 * (2 ** attempt))
                time.sleep(delay)
                continue
            if exc.code == 429:
                raise VerdictRateLimitError(f"LLM rate limit exceeded (429): {err_body}") from exc
            raise VerdictConnectionError(f"LLM HTTP {exc.code}: {err_body}") from exc
        except (TimeoutError, socket.timeout) as exc:
            raise VerdictTimeoutError(f"LLM request timed out after {cfg['timeout']}s.") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise VerdictTimeoutError(f"LLM request timed out after {cfg['timeout']}s.") from exc
            raise VerdictConnectionError(
                f"Could not connect to LLM server at {url}: {exc.reason}"
            ) from exc

    raise VerdictRateLimitError("LLM request failed after retries.")


def generate_verdict(
    conversation: List[dict],
    classification: dict,
    speakers: Optional[List[str]] = None,
    uploader: Optional[str] = None,
) -> dict:
    """
    Generate and Pydantic-validate an AITA verdict for a conversation and its classifier output.

    Retries once if JSON parsing or Pydantic validation (e.g. invalid message IDs) fails.
    """
    if not conversation:
        raise ValueError("Conversation must contain at least one message.")

    cfg = _get_config()
    normalized_conv = [
        {
            "id": int(m.get("id", idx + 1)),
            "speaker": str(m.get("speaker") or "Unknown"),
            "text": str(m.get("text") or ""),
        }
        for idx, m in enumerate(conversation)
    ]
    id_to_speaker = {m["id"]: m["speaker"] for m in normalized_conv}
    speaker_list, asker = _resolve_speakers(normalized_conv, speakers, uploader)
    schema = _build_json_schema(speaker_list)

    user_prompt = _format_user_prompt(normalized_conv, classification, speaker_list, asker)
    messages: List[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    last_error: Optional[Exception] = None
    for parse_attempt in range(2):
        temp = cfg["temperature"] if parse_attempt == 0 else 0.0
        raw_content = _call_chat_completion(messages, schema, cfg, temperature=temp)
        cleaned = _strip_json_wrappers(raw_content)
        try:
            parsed = json.loads(cleaned)
            validated = VerdictResult.model_validate(
                parsed,
                context={"id_to_speaker": id_to_speaker, "speakers": speaker_list},
            )
            return validated.model_dump()
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_error = exc
            if parse_attempt == 0:
                valid_ids = ", ".join(str(i) for i in id_to_speaker)
                messages.append({"role": "assistant", "content": raw_content})
                messages.append({
                    "role": "user",
                    "content": (
                        f"Your JSON failed validation: {exc}. "
                        f"Return ONLY valid JSON. verdict must be one of NTA, YTA, ESH, NAH; "
                        f"every problematic_messages id must be one of [{valid_ids}]; "
                        f"and perspectives must include keys {list(speaker_list)}."
                    ),
                })

    raise VerdictGenerationError(f"LLM returned invalid verdict JSON after retry: {last_error}")
