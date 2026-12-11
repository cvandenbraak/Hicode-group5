"""Lightweight Rasa CALM flow & domain simulator for fast offline unit testing.

Loads the real domain.yml, data/flows.yml, data/patterns.yml, and executes the real
custom actions in actions/ so flow graph wiring, slot persistence, response rendering,
contextual buttons, and UX invariants can be checked offline in milliseconds without
LLM calls.

Note: Because callers pass `start_flow` / `set_slots` explicitly, this harness does NOT
evaluate the LLM Command Generator (`SingleStepLLMCommandGenerator`). For true end-to-end
evaluation of flow routing and slot extraction from raw user text, run the native Rasa
Pro E2E test suite (`tests/e2e_test_cases.yml` via `./scripts/run_e2e_tests.sh`).
"""

from __future__ import annotations

import re
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ensure_rasa_sdk_stub() -> None:
    if "rasa_sdk" in sys.modules:
        return

    rasa_sdk = types.ModuleType("rasa_sdk")
    events_mod = types.ModuleType("rasa_sdk.events")
    executor_mod = types.ModuleType("rasa_sdk.executor")

    class Action:
        def name(self) -> str:
            raise NotImplementedError

    class Tracker:
        def __init__(self, slots=None, latest_text=""):
            self.slots = slots or {}
            self.latest_message = {"text": latest_text}

        def get_slot(self, key):
            return self.slots.get(key)

    class CollectingDispatcher:
        def __init__(self):
            self.messages = []

        def utter_message(self, text=None, **kwargs):
            self.messages.append({"text": text, **kwargs})

    def SlotSet(key, value=None):  # noqa: N802
        return {"event": "slot", "name": key, "value": value}

    rasa_sdk.Action = Action
    rasa_sdk.Tracker = Tracker
    events_mod.SlotSet = SlotSet
    executor_mod.CollectingDispatcher = CollectingDispatcher

    sys.modules["rasa_sdk"] = rasa_sdk
    sys.modules["rasa_sdk.events"] = events_mod
    sys.modules["rasa_sdk.executor"] = executor_mod


_ensure_rasa_sdk_stub()

import actions as act  # noqa: E402
from rasa_sdk import Tracker  # noqa: E402
from rasa_sdk.executor import CollectingDispatcher  # noqa: E402


# ---------------------------------------------------------------------------
# Pure-Python YAML loader (supports anchors, aliases, | and > block scalars)
# ---------------------------------------------------------------------------

def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_scalar(val: str, anchors: Dict[str, Any]) -> Any:
    val = val.strip()
    if val.startswith("*"):
        return anchors[val[1:].strip()]
    if val in {"null", "~", ""}:
        return None
    if val in {"true", "True"}:
        return True
    if val in {"false", "False"}:
        return False
    if val == "[]":
        return []
    if val == "{}":
        return {}
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    try:
        if "." in val:
            return float(val)
        return int(val)
    except ValueError:
        return val


def load_yaml_file(path: Path) -> Any:
    try:
        import yaml  # type: ignore

        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except ImportError:
        pass

    raw_lines = path.read_text(encoding="utf-8").splitlines()
    lines: List[Tuple[int, str]] = []
    for raw in raw_lines:
        stripped = _strip_comment(raw)
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        lines.append((indent, stripped[indent:]))

    anchors: Dict[str, Any] = {}

    def parse_block_scalar(idx: int, parent_indent: int, style: str) -> Tuple[str, int]:
        # Re-read from raw_lines? Better to preserve blank lines from raw_lines!
        # Find corresponding raw content directly by scanning raw_lines is overkill;
        # use the cleaned lines with single newline / space joining.
        buf: List[str] = []
        block_indent: Optional[int] = None
        while idx < len(lines):
            ind, txt = lines[idx]
            if ind <= parent_indent:
                break
            if block_indent is None:
                block_indent = ind
            buf.append((" " * max(0, ind - block_indent)) + txt)
            idx += 1
        if style.startswith("|"):
            return "\n".join(buf), idx
        # Folded '>'
        return " ".join(part.strip() for part in buf), idx

    def parse_node(idx: int, expected_indent: int) -> Tuple[Any, int]:
        if idx >= len(lines):
            return None, idx
        ind, txt = lines[idx]
        if txt.startswith("- "):
            return parse_list(idx, ind)
        return parse_dict(idx, ind)

    def parse_list(idx: int, list_indent: int) -> Tuple[List[Any], int]:
        items: List[Any] = []
        while idx < len(lines):
            ind, txt = lines[idx]
            if ind < list_indent or not txt.startswith("- "):
                break
            if ind > list_indent:
                break
            rest = txt[2:].strip()
            if not rest:
                val, idx = parse_node(idx + 1, list_indent + 2)
                items.append(val)
                continue

            # Check for "- key: val" (mapping item inside list)
            colon_match = re.match(r'^([A-Za-z0-9_.-]+|"[^"]+"|\'[^\']+\')\s*:(.*)$', rest)
            if colon_match:
                item_dict: Dict[str, Any] = {}
                key = colon_match.group(1).strip("\"'")
                val_part = colon_match.group(2).strip()
                item_indent = list_indent + 2
                if val_part in {"|", ">", "|-", ">-"}:
                    s_val, idx = parse_block_scalar(idx + 1, list_indent, val_part)
                    item_dict[key] = s_val
                elif val_part.startswith("&"):
                    anchor_name = val_part.split()[0][1:]
                    after = val_part[len(anchor_name) + 1 :].strip()
                    if after in {"|", ">", "|-", ">-"}:
                        s_val, idx = parse_block_scalar(idx + 1, list_indent, after)
                        anchors[anchor_name] = s_val
                        item_dict[key] = s_val
                    else:
                        anchors[anchor_name] = _parse_scalar(after, anchors)
                        item_dict[key] = anchors[anchor_name]
                        idx += 1
                elif val_part == "":
                    if idx + 1 < len(lines) and lines[idx + 1][0] > list_indent:
                        sub_val, idx = parse_node(idx + 1, item_indent)
                        item_dict[key] = sub_val
                    else:
                        item_dict[key] = None
                        idx += 1
                else:
                    item_dict[key] = _parse_scalar(val_part, anchors)
                    idx += 1

                # Parse remaining keys of this dict item at indent >= item_indent
                if idx < len(lines) and lines[idx][0] == item_indent and not lines[idx][1].startswith("- "):
                    more_dict, idx = parse_dict(idx, item_indent)
                    item_dict.update(more_dict)
                items.append(item_dict)
            else:
                items.append(_parse_scalar(rest, anchors))
                idx += 1
        return items, idx

    def parse_dict(idx: int, dict_indent: int) -> Tuple[Dict[str, Any], int]:
        mapping: Dict[str, Any] = {}
        while idx < len(lines):
            ind, txt = lines[idx]
            if ind < dict_indent or txt.startswith("- "):
                break
            if ind > dict_indent:
                break
            m = re.match(r'^([^:]+?)\s*:(.*)$', txt)
            if not m:
                idx += 1
                continue
            key = m.group(1).strip().strip("\"'")
            val_part = m.group(2).strip()
            anchor_name: Optional[str] = None
            if val_part.startswith("&"):
                parts = val_part.split(None, 1)
                anchor_name = parts[0][1:]
                val_part = parts[1].strip() if len(parts) > 1 else ""

            if val_part in {"|", ">", "|-", ">-"}:
                val, idx = parse_block_scalar(idx + 1, dict_indent, val_part)
            elif val_part == "":
                if idx + 1 < len(lines) and lines[idx + 1][0] > dict_indent:
                    val, idx = parse_node(idx + 1, dict_indent + 2)
                else:
                    val = None
                    idx += 1
            else:
                val = _parse_scalar(val_part, anchors)
                idx += 1

            if anchor_name:
                anchors[anchor_name] = val
            mapping[key] = val
        return mapping, idx

    root, _ = parse_node(0, 0)
    return root


# ---------------------------------------------------------------------------
# Action registry & CalmSimulator
# ---------------------------------------------------------------------------

CUSTOM_ACTIONS = {
    obj().name(): obj()
    for obj in vars(act).values()
    if isinstance(obj, type) and issubclass(obj, act.Action) and obj is not act.Action
}


class _AttrDict(dict):
    def __getattr__(self, item):
        return self.get(item)


@dataclass
class FlowFrame:
    flow_id: str
    flow_name: str
    steps: List[Dict[str, Any]]
    step_idx: int = 0
    waiting_slot: Optional[str] = None
    waiting_step: Optional[Dict[str, Any]] = None


@dataclass
class TurnResult:
    user_message: str
    bot_messages: List[str]
    slots_snapshot: Dict[str, Any]
    active_flow: Optional[str]
    bot_buttons: List[Dict[str, str]] = field(default_factory=list)


class CalmSimulator:
    """Executes real domain.yml, flows.yml, patterns.yml, and actions.py."""

    def __init__(self, root: Path = ROOT):
        self.domain = load_yaml_file(root / "domain.yml")
        flows_data = load_yaml_file(root / "data" / "flows.yml")
        patterns_data = load_yaml_file(root / "data" / "patterns.yml")

        self.flows: Dict[str, Dict[str, Any]] = {}
        self.flows.update(flows_data.get("flows", {}))
        self.flows.update(patterns_data.get("flows", {}))

        self.slots: Dict[str, Any] = {}
        for slot_name, cfg in self.domain.get("slots", {}).items():
            self.slots[slot_name] = cfg.get("initial_value", None)

        self.responses: Dict[str, List[Dict[str, Any]]] = self.domain.get("responses", {})
        self.stack: List[FlowFrame] = []
        self.context: Dict[str, Any] = {}
        self.transcript: List[Tuple[str, str]] = []
        self.turn_history: List[TurnResult] = []
        self.latest_user_text: str = ""

    def _eval_condition(self, expr: str) -> bool:
        env = {
            "slots": _AttrDict(self.slots),
            "context": _AttrDict(self.context),
            "True": True,
            "False": False,
            "None": None,
            "true": True,
            "false": False,
            "null": None,
        }
        return bool(eval(expr, {"__builtins__": {}}, env))  # noqa: S307

    def _render_response_with_buttons(self, response_name: str) -> Tuple[str, List[Dict[str, str]]]:
        if response_name == "utter_flow_cancelled_rasa":
            return "Okay, I've cancelled that.", []
        variants = self.responses.get(response_name)
        if not variants:
            raise KeyError(f"Unknown response: {response_name}")

        chosen_variant: Optional[Dict[str, Any]] = None
        for variant in variants:
            cond = variant.get("condition")
            if cond is None or self._eval_condition(cond):
                chosen_variant = variant
                break
        if chosen_variant is None:
            chosen_variant = variants[-1]

        chosen_text = chosen_variant.get("text", "")

        def _replace(match: re.Match) -> str:
            slot_key = match.group(1)
            val = self.slots.get(slot_key)
            return str(val) if val is not None else "None"

        rendered = re.sub(r"\{([a-zA-Z0-9_]+)\}", _replace, chosen_text).strip()
        buttons = list(chosen_variant.get("buttons") or [])
        return rendered, buttons

    def _render_response(self, response_name: str) -> str:
        text, _ = self._render_response_with_buttons(response_name)
        return text

    def _run_action(self, action_name: str, out_messages: List[str], out_buttons: List[Dict[str, str]]) -> None:
        if action_name == "action_cancel_flow":
            return
        if action_name.startswith("utter_"):
            text, buttons = self._render_response_with_buttons(action_name)
            out_messages.append(text)
            if buttons:
                out_buttons[:] = buttons
            return
        action_obj = CUSTOM_ACTIONS.get(action_name)
        if action_obj is None:
            raise KeyError(f"Unknown action: {action_name}")
        tracker = Tracker(slots=dict(self.slots), latest_text=self.latest_user_text)
        tracker.stack = [
            (
                {
                    "type": "pattern_cancel_flow",
                    "flow_id": "pattern_cancel_flow",
                    "canceled_name": self.context.get("canceled_name"),
                }
                if f.flow_id == "pattern_cancel_flow"
                else {"type": "flow", "flow_id": f.flow_id.split("::")[0]}
            )
            for f in self.stack
        ]
        tracker.events = [{"event": "user", "text": t} for who, t in self.transcript if who == "user"]
        dispatcher = CollectingDispatcher()
        events = action_obj.run(dispatcher, tracker, self.domain)
        for ev in events or []:
            if ev.get("event") == "slot":
                self.slots[ev["name"]] = ev["value"]
        for msg in dispatcher.messages:
            if msg.get("text"):
                out_messages.append(msg["text"].strip())
            if msg.get("buttons"):
                out_buttons[:] = list(msg["buttons"])

    def _end_frame(self) -> None:
        """Pop the top frame; like Rasa, reset the slots the flow collected or set (unless persisted)."""
        frame = self.stack.pop()
        flow = self.flows.get(frame.flow_id.split("::")[0])
        if not flow or "::" in frame.flow_id:
            return
        persisted = set(flow.get("persisted_slots") or [])
        names = set()

        def walk(steps):
            for st in steps or []:
                if not isinstance(st, dict):
                    continue
                if "collect" in st:
                    names.add(st["collect"])
                for entry in st.get("set_slots") or []:
                    names.update(entry.keys())
                nxt = st.get("next")
                if isinstance(nxt, list):
                    for br in nxt:
                        for key in ("then", "else"):
                            if isinstance(br.get(key), list):
                                walk(br[key])

        walk(flow.get("steps"))
        for name in names - persisted:
            self.slots[name] = (self.domain.get("slots", {}).get(name) or {}).get("initial_value", None)

    def _find_step_index(self, steps: List[Dict[str, Any]], step_id: str) -> int:
        for i, step in enumerate(steps):
            if step.get("id") == step_id:
                return i
        raise KeyError(f"Unknown step id '{step_id}'")

    def _push_flow(self, flow_id: str) -> None:
        flow = self.flows[flow_id]
        flow_name = flow.get("name", flow_id.replace("_", " "))
        self.stack.append(
            FlowFrame(flow_id=flow_id, flow_name=flow_name, steps=list(flow.get("steps", [])))
        )

    def _advance(self, out_messages: List[str], out_buttons: List[Dict[str, str]]) -> None:
        steps_executed = 0
        while self.stack:
            steps_executed += 1
            if steps_executed > 60:
                raise RuntimeError("Infinite flow loop detected")

            frame = self.stack[-1]
            if frame.step_idx >= len(frame.steps):
                self._end_frame()
                continue

            step = frame.steps[frame.step_idx]

            # 1. set_slots
            if "set_slots" in step:
                for entry in step["set_slots"]:
                    for k, v in entry.items():
                        self.slots[k] = v
                self._apply_next(frame, step, out_messages)
                continue

            # 2. collect
            if "collect" in step:
                slot_name = step["collect"]
                ask_before = bool(step.get("ask_before_filling", False))
                needs_ask = (
                    (ask_before and frame.waiting_slot != slot_name)
                    or (not ask_before and self.slots.get(slot_name) is None)
                )
                if needs_ask:
                    utter_name = step.get("utter") or f"utter_ask_{slot_name}"
                    text, buttons = self._render_response_with_buttons(utter_name)
                    out_messages.append(text)
                    if buttons:
                        out_buttons[:] = buttons
                    frame.waiting_slot = slot_name
                    frame.waiting_step = step
                    return
                # Slot is now filled; clear waiting state and follow next
                frame.waiting_slot = None
                frame.waiting_step = None
                self._apply_next(frame, step, out_messages)
                continue

            # 3. action
            if "action" in step:
                self._run_action(step["action"], out_messages, out_buttons)
                self._apply_next(frame, step, out_messages)
                continue

            # 4. noop
            if step.get("noop"):
                self._apply_next(frame, step, out_messages)
                continue

            # 5. call (subflow)
            if "call" in step:
                target_flow = step["call"]
                frame.step_idx += 1
                self._push_flow(target_flow)
                continue

            # 6. link (replace current flow)
            if "link" in step:
                target_flow = step["link"]
                self._end_frame()
                self._push_flow(target_flow)
                continue

            raise ValueError(f"Unsupported step structure: {step}")

    def _apply_next(self, frame: FlowFrame, step: Dict[str, Any], out_messages: List[str]) -> None:
        nxt = step.get("next")
        if nxt is None:
            frame.step_idx += 1
            return
        if isinstance(nxt, str):
            if nxt == "END":
                self._end_frame()
            else:
                frame.step_idx = self._find_step_index(frame.steps, nxt)
            return
        if isinstance(nxt, list):
            for branch in nxt:
                if "if" in branch:
                    if self._eval_condition(branch["if"]):
                        self._take_branch(frame, branch["then"], out_messages)
                        return
                elif "else" in branch:
                    self._take_branch(frame, branch["else"], out_messages)
                    return
        frame.step_idx += 1

    def _take_branch(self, frame: FlowFrame, target: Any, out_messages: List[str]) -> None:
        if isinstance(target, str):
            if target == "END":
                self._end_frame()
            else:
                frame.step_idx = self._find_step_index(frame.steps, target)
            return
        if isinstance(target, list):
            # Execute inline steps list, replacing the rest of this step
            inline_frame = FlowFrame(
                flow_id=f"{frame.flow_id}::inline",
                flow_name=frame.flow_name,
                steps=target,
            )
            # If the inline branch explicitly ends with END, pop parent too via marker
            self.stack.pop()
            self.stack.append(inline_frame)
            return
        raise ValueError(f"Unsupported branch target: {target}")

    def send_user_turn(
        self,
        text: str,
        *,
        start_flow: Optional[str] = None,
        set_slots: Optional[Dict[str, Any]] = None,
        cancel_active_flow: bool = False,
        context: Optional[Dict[str, Any]] = None,
    ) -> TurnResult:
        """Simulate one user message + CALM command execution until bot awaits input."""
        self.latest_user_text = text
        self.transcript.append(("user", text))
        self.context = dict(context or {})

        if set_slots:
            for k, v in set_slots.items():
                self.slots[k] = v

        if cancel_active_flow and self.stack:
            canceled = self.stack.pop()
            self.context["canceled_name"] = canceled.flow_name
            self._push_flow("pattern_cancel_flow")
        elif start_flow:
            # Interrupt or push pattern/new flow
            if start_flow.startswith("pattern_"):
                self._push_flow(start_flow)
            else:
                self.stack.clear()
                self._push_flow(start_flow)

        out_messages: List[str] = []
        out_buttons: List[Dict[str, str]] = []
        self._advance(out_messages, out_buttons)

        for msg in out_messages:
            self.transcript.append(("bot", msg))

        active = self.stack[-1].flow_id if self.stack else None
        result = TurnResult(
            user_message=text,
            bot_messages=out_messages,
            slots_snapshot=dict(self.slots),
            active_flow=active,
            bot_buttons=out_buttons,
        )
        self.turn_history.append(result)
        return result
