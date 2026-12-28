"""Choose a delivery instruction block from completed, public execution events."""
import json
from functools import lru_cache
from pathlib import Path
import sys

_BASE_TOOLS = Path(__file__).resolve().parent.parent / "handoff" / "tools" / "r21"
if str(_BASE_TOOLS) not in sys.path:
    sys.path.append(str(_BASE_TOOLS))
from prompt_changes import rewrite_system


def _successful(event, decision, skill=None):
    action = event.get("decision") or {}
    return ((event.get("result") or {}).get("status") == "SUCCESS"
            and action.get("decision") == decision
            and (skill is None or action.get("skill") == skill))


def delivery_window(state):
    """An answered observation, optionally followed by a location reply and/or arrival."""
    history = state["events"]
    end = len(history)
    if end and _successful(history[end - 1], "CALL", "MOVE_TO"):
        end -= 1
    if end and _successful(history[end - 1], "ASK"):
        spec = history[end - 1]["decision"].get("reply_spec") or {}
        if spec.get("kind") == "LOCATION":
            end -= 1
    if not end or not _successful(history[end - 1], "CALL", "OBSERVE"):
        return False
    feedback = history[end - 1]["result"].get("data") or {}
    return (feedback.get("answer_status") == "ANSWERED"
            and (feedback.get("answer") or {}).get("value") is not None)


@lru_cache(maxsize=16)
def _delivery_system(text):
    return rewrite_system(text, "delivery")


def apply(request, state=None):
    """Only switch the R20 system's delivery paragraph inside the observation window."""
    messages = request["messages"]
    if not messages or messages[0]["role"] != "system" or messages[-1]["role"] != "user":
        raise ValueError("Expected a complete R20 step request")
    if state is None:
        state = json.loads(messages[-1]["content"])
    if not delivery_window(state):
        return request
    first = messages[0]
    system = {**first, "content": _delivery_system(first["content"])}
    return {**request, "messages": [system, *messages[1:]]}
