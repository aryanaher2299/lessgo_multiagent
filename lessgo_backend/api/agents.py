"""The multi-agent trip planner (orchestrator-workers pattern).

  planner  ->  flights | hotels | activities | budget  ->  synthesizer
  (JSON)       run in parallel threads                     (structured itinerary)

Every "agent" is the same Gemini model with a different system prompt.
"""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache

from django.conf import settings
from google import genai
from google.genai import types
from pydantic import BaseModel

log = logging.getLogger(__name__)


class AgentError(Exception):
    """The pipeline could not produce an itinerary."""


class Day(BaseModel):
    day: int
    title: str
    morning: str
    afternoon: str
    evening: str


class Itinerary(BaseModel):
    destination: str
    summary: str
    days: list[Day]
    estimated_total_cost_usd: float
    tips: list[str]


WORKERS = {
    "flights": "You are a flights specialist. Suggest realistic flight options and timing tips.",
    "hotels": "You are a hotels specialist. Suggest areas and 2 hotel options at different prices.",
    "activities": "You are an activities specialist. Suggest a day by day activity list, grouped by area.",
    "budget": "You are a budget specialist. Estimate costs per category and flag overspending.",
}


@lru_cache
def _client():
    return genai.Client(api_key=settings.GEMINI_API_KEY)


def _llm(system: str, user: str, *, schema=None, json_mode: bool = False):
    """The one model call every agent uses. Returns text, or a parsed object if schema is given."""
    config = types.GenerateContentConfig(
        system_instruction=system,
        # MEMORIZE: JSON mode / response_schema force machine-readable output.
        response_mime_type="application/json" if (schema or json_mode) else "text/plain",
        response_schema=schema,
    )
    for attempt in range(3):
        try:
            resp = _client().models.generate_content(model=settings.GEMINI_MODEL, contents=user, config=config)
            break
        except Exception as e:  # network, quota, bad key...
            # 503 "high demand" is common and temporary, so retry it with a short backoff.
            if "503" in str(e) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise AgentError(str(e)) from e
    out = resp.parsed if schema else resp.text
    if not out:
        raise AgentError("empty model response")
    return out


def _with_history(request: str, recent: list) -> str:
    """Adds the user's recent trips (from Redis) so agents can personalize."""
    places = "; ".join(r["destination"] for r in recent if r.get("destination"))
    if not places:
        return request
    return f"{request}\n\nUser's recent trips (personalize, avoid repeating unless asked): {places}"


def _plan(request: str, recent: list) -> list[dict]:
    """ORCHESTRATOR: decides which specialists run and what each one does."""
    system = (
        "You are a trip planning orchestrator. Split the request into subtasks, one per specialist needed. "
        f"Allowed workers: {list(WORKERS)}. "
        'Reply with a JSON list: [{"worker": "...", "task": "..."}]'
    )
    raw = _llm(system, _with_history(request, recent), json_mode=True)
    try:
        subtasks = [
            s for s in json.loads(raw)
            if isinstance(s, dict) and s.get("worker") in WORKERS and s.get("task")
        ]
    except (ValueError, TypeError):
        subtasks = []
    # Fallback: if the plan is unusable, run every specialist on the raw request.
    return subtasks or [{"worker": w, "task": request} for w in WORKERS]


def _run_worker(subtask: dict) -> tuple[str, str | None]:
    """One specialist. A failure drops that specialist only, not the whole trip."""
    name = subtask["worker"]
    try:
        return name, _llm(WORKERS[name], subtask["task"])
    except AgentError:
        log.exception("worker %s failed", name)
        return name, None


def _synthesize(request: str, notes: list[tuple[str, str]], recent: list) -> Itinerary:
    """Merges the specialists' notes into one structured itinerary and resolves conflicts."""
    system = (
        "You merge specialist notes into one day by day itinerary. "
        "Resolve conflicts (e.g. hotel area vs activities) and keep the budget realistic."
    )
    joined = "\n\n".join(f"## {name}\n{text}" for name, text in notes)
    return _llm(system, f"Request: {_with_history(request, recent)}\n\nSpecialist notes:\n{joined}", schema=Itinerary)


def plan_trip_events(request: str, recent: list | tuple = ()):
    """Same pipeline as plan_trip, but yields an event as each agent starts and finishes,
    so a frontend can watch the agents work live (used by the guest demo stream)."""
    recent = list(recent)
    yield {"type": "agent_start", "agent": "planner"}
    subtasks = _plan(request, recent)
    yield {"type": "plan", "subtasks": subtasks}
    for s in subtasks:
        yield {"type": "agent_start", "agent": s["worker"], "task": s["task"]}
    notes = []
    with ThreadPoolExecutor(max_workers=len(subtasks)) as pool:
        futures = [pool.submit(_run_worker, s) for s in subtasks]
        for f in as_completed(futures):  # report each specialist the moment it finishes
            name, text = f.result()
            yield {"type": "agent_done", "agent": name, "ok": bool(text), "output": text or ""}
            if text:
                notes.append((name, text))
    if not notes:
        raise AgentError("all specialist agents failed")
    yield {"type": "agent_start", "agent": "synthesizer"}
    itinerary = _synthesize(request, notes, recent).model_dump()
    yield {"type": "itinerary", "itinerary": itinerary}


def plan_trip(request: str, recent: list | tuple = ()) -> dict:
    """Public entry point. Returns the itinerary as a plain dict (ready for JSON / Supabase)."""
    for event in plan_trip_events(request, recent):
        if event["type"] == "itinerary":
            return event["itinerary"]
    raise AgentError("pipeline ended without an itinerary")
