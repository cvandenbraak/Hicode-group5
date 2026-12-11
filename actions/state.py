"""Reading the tracker and writing conversation state.

Two kinds of slots:

* Flow slots (collected values, `attempts`, `answer_valid`, ...) are listed in the flow's
  `set_slots` / `collect` steps, so Rasa resets them automatically when the flow ends.
* Memory slots (`last_topic`, `last_municipality`, `known_*`, ...) are only ever written by
  actions, so they survive across flows. They let the bot answer back-references such as
  "where do I do that in that city?" or "back to the permit thing".
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from rasa_sdk import Tracker
from rasa_sdk.events import SlotSet

from .knowledge import AMOUNT_RE, extract_dutch_city, find_terms_in_text, normalize_municipality

Events = List[Dict[str, Any]]


# ---------------------------------------------------------------------------
# Reading the tracker
# ---------------------------------------------------------------------------


def latest_text(tracker: Tracker) -> str:
    return ((tracker.latest_message or {}).get("text") or "").strip()


def user_messages(tracker: Any) -> List[str]:
    """All user texts in this conversation (oldest first), ending with the latest message."""
    texts: List[str] = []
    for ev in getattr(tracker, "events", None) or []:
        if isinstance(ev, dict) and ev.get("event") == "user" and ev.get("text"):
            texts.append(str(ev["text"]))
    latest = ((getattr(tracker, "latest_message", None) or {}).get("text") or "").strip()
    if latest and (not texts or texts[-1] != latest):
        texts.append(latest)
    return texts


def last_bot_answer(tracker: Any) -> Optional[str]:
    """The last substantial bot message before the user's latest message (for "huh?")."""
    events = [e for e in (getattr(tracker, "events", None) or []) if isinstance(e, dict)]
    last_user = max((i for i, e in enumerate(events) if e.get("event") == "user"), default=len(events))
    for ev in reversed(events[:last_user]):
        text = (ev.get("text") or "").strip() if ev.get("event") == "bot" else ""
        if len(text) > 80:
            return text
    return None


def bot_spoke_this_turn(tracker: Any) -> bool:
    """True if a bot message was already sent after the user's latest message."""
    events = [e for e in (getattr(tracker, "events", None) or []) if isinstance(e, dict)]
    for ev in reversed(events):
        if ev.get("event") == "user":
            return False
        if ev.get("event") == "bot" and (ev.get("text") or "").strip():
            return True
    return False


_COLLECT_INTERNALS = {"action_listen", "action_run_slot_rejections"}


def only_collect_ran_this_turn(tracker: Any) -> bool:
    """True when the user just answered a question and nothing but the collect step ran since.

    A `validate_<slot>` hook also runs when a question is first reached (right after the
    message that started the flow); this tells the two apart.
    """
    events = [e for e in (getattr(tracker, "events", None) or []) if isinstance(e, dict)]
    for ev in reversed(events):
        if ev.get("event") == "user":
            return True
        if ev.get("event") == "bot" and (ev.get("text") or "").strip():
            return False
        name = ev.get("name") or ""
        if ev.get("event") == "action" and name not in _COLLECT_INTERNALS and not name.startswith("validate_"):
            return False
    return False


def llm_started_flow(tracker: Any) -> bool:
    """True if the command generator also started a new flow this turn (that flow will answer)."""
    commands = (getattr(tracker, "latest_message", None) or {}).get("commands") or []
    return any(isinstance(c, dict) and c.get("command") == "start flow" for c in commands)


def _frames(tracker: Any) -> List[Dict[str, Any]]:
    return [f for f in (getattr(tracker, "stack", None) or []) if isinstance(f, dict)]


def active_flow(tracker: Any) -> Optional[str]:
    """Id of the top-most user flow on the dialogue stack (patterns are skipped)."""
    for frame in reversed(_frames(tracker)):
        if frame.get("type") == "flow" and frame.get("flow_id"):
            return frame["flow_id"]
    return None


def collecting(tracker: Any) -> Optional[str]:
    """Name of the slot the bot is currently asking for, if any."""
    for frame in reversed(_frames(tracker)):
        if frame.get("type") == "pattern_collect_information":
            return frame.get("collect")
    return None


def canceled_flow(tracker: Any) -> Optional[str]:
    """Id-style name ("offer_more_help") of the flow pattern_cancel_flow is cancelling."""
    for frame in reversed(_frames(tracker)):
        if frame.get("type") == "pattern_cancel_flow":
            return (frame.get("canceled_name") or "").strip().lower().replace(" ", "_") or None
    return None


def cannot_handle_reason(tracker: Any) -> Optional[str]:
    for frame in reversed(_frames(tracker)):
        if frame.get("type") == "pattern_cannot_handle":
            return frame.get("reason")
    return None


def richest_letter_text(tracker: Any) -> str:
    """The richer of letter_content / uploaded_letter_text (the LLM sometimes overwrites letter_content)."""
    candidates = [
        (tracker.get_slot("letter_content") or "").strip(),
        (tracker.get_slot("uploaded_letter_text") or "").strip(),
    ]
    candidates = [c for c in candidates if c]
    return max(
        candidates,
        key=lambda c: (len(find_terms_in_text(c)) + len(AMOUNT_RE.findall(c)), len(c)),
        default="",
    )


# ---------------------------------------------------------------------------
# Answer validation: one counter and one flag for whatever question is being asked
# ---------------------------------------------------------------------------


def attempts(tracker: Tracker) -> int:
    return int(tracker.get_slot("attempts") or 0)


def accepted(*events: Dict[str, Any]) -> Events:
    """The answer to the current question was usable."""
    return [SlotSet("answer_valid", True), SlotSet("attempts", 0), *events]


def rejected(tracker: Tracker, *events: Dict[str, Any]) -> Events:
    """The answer was not usable: count a failed attempt so the flow can refer after three."""
    return [SlotSet("answer_valid", False), SlotSet("attempts", attempts(tracker) + 1), *events]


def failed_attempts(tracker: Tracker) -> int:
    """How many failed answers there will be after counting this one."""
    return attempts(tracker) + 1


# ---------------------------------------------------------------------------
# Conversation memory
# ---------------------------------------------------------------------------


class Memory:
    """What the user told us earlier in the conversation, for answering back-references."""

    def __init__(self, tracker: Any):
        get = tracker.get_slot
        self.topic: Optional[str] = get("last_topic")
        self.city: Optional[str] = get("last_municipality")
        self.city_website: Optional[str] = get("municipality_website")
        self.city_housing_url: Optional[str] = get("municipality_housing_url")
        self.city_phone: Optional[str] = get("municipality_phone")
        self.nationality: Optional[str] = get("known_nationality")
        self.eu_citizen: Optional[bool] = get("known_eu_citizen")
        self.stay_duration: Optional[str] = get("known_stay_duration")
        self.last_answer: Optional[str] = last_bot_answer(tracker)
        if not self.city:
            self._city_from_conversation(tracker)

    def _city_from_conversation(self, tracker: Any) -> None:
        """No city remembered yet: use the latest Dutch city the user named ('gemeente Tilburg')."""
        for text in reversed(user_messages(tracker)[-8:]):
            city = extract_dutch_city(text, preps="in|to|into|naar|gemeente|municipality\\s+of|from")
            display, info, valid = normalize_municipality(city) if city else (None, None, False)
            if valid and display and info:
                self.city, self.city_website = display, info["registration_url"]
                self.city_housing_url, self.city_phone = info["housing_url"], info["phone"]
                return

    @property
    def has_permit_facts(self) -> bool:
        return self.eu_citizen is not None and bool(self.stay_duration)

    def city_info(self) -> Optional[Dict[str, Any]]:
        if not self.city:
            return None
        display, info, valid = normalize_municipality(self.city)
        return info if valid and display and info else None


def remember_city(display: str, info: Dict[str, Any]) -> Events:
    """Store a validated municipality as the conversation's current city."""
    return [
        SlotSet("last_municipality", display),
        SlotSet("municipality_website", info["registration_url"]),
        SlotSet("municipality_housing_url", info["housing_url"]),
        SlotSet("municipality_phone", info["phone"]),
    ]


def remember_permit_facts(nationality: Optional[str], eu_citizen: Optional[bool], stay: Optional[str]) -> Events:
    events: Events = []
    if nationality:
        events.append(SlotSet("known_nationality", nationality))
    if eu_citizen is not None:
        events.append(SlotSet("known_eu_citizen", eu_citizen))
    if stay:
        events.append(SlotSet("known_stay_duration", stay))
    return events


def remember_topic(topic: str) -> Events:
    return [SlotSet("last_topic", topic)]
