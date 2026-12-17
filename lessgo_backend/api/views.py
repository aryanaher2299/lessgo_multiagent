"""HTTP layer: parses requests, enforces login, and calls the other modules.
Nothing here knows how the agents, Redis or Supabase work internally."""
import json
import logging
from datetime import datetime, timezone
from functools import wraps

from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import agents, cache, supa

log = logging.getLogger(__name__)


def _body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _error(message: str, status: int) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


def auth_required(view):
    """Reads 'Authorization: Bearer <Supabase access token>', asks Supabase who owns it,
    and sets request.user_id. Responds 401 otherwise."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        header = request.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        user_id = supa.verify_token(token) if token else None
        if not user_id:
            return _error("missing or invalid token", 401)
        request.user_id = user_id
        return view(request, *args, **kwargs)
    return wrapper


@require_GET
def health(request):
    return JsonResponse({"status": "ok"})


@require_POST
def signup(request):
    body = _body(request)
    if not body.get("email") or not body.get("password"):
        return _error("email and password are required", 400)
    try:
        return JsonResponse(supa.sign_up(body["email"], body["password"]), status=201)
    except supa.AuthError as e:
        return _error(str(e), 400)


@require_POST
def login(request):
    body = _body(request)
    if not body.get("email") or not body.get("password"):
        return _error("email and password are required", 400)
    try:
        return JsonResponse(supa.login(body["email"], body["password"]))
    except supa.AuthError as e:
        return _error(str(e), 401)


@require_http_methods(["GET", "POST"])
@auth_required
def itineraries(request):
    if request.method == "GET":
        return JsonResponse({"itineraries": supa.list_itineraries(request.user_id)})
    return _create_itinerary(request)


def _create_itinerary(request):
    """The main flow: Redis -> agents -> Supabase -> Redis."""
    prompt = str(_body(request).get("request", "")).strip()
    if not 3 <= len(prompt) <= 1000:
        return _error("'request' must be 3 to 1000 characters", 400)
    if not cache.allow_plan_request(request.user_id):
        return _error("rate limit reached, try again later", 429)

    recent = cache.get_recent(request.user_id)           # 1. what did this user plan recently?
    try:
        itinerary = agents.plan_trip(prompt, recent)     # 2. multi-agent pipeline
    except agents.AgentError:
        log.exception("agent pipeline failed")
        return _error("could not generate an itinerary, please try again", 502)

    saved = supa.save_itinerary(request.user_id, prompt, itinerary)  # 3. permanent storage
    cache.push_recent(request.user_id, {                              # 4. fast recent-trips list
        "itinerary_id": saved["id"],
        "destination": itinerary["destination"],
        "request": prompt,
        "at": datetime.now(timezone.utc).isoformat(),
    })
    return JsonResponse(saved, status=201)


@require_GET
@auth_required
def itinerary_detail(request, itinerary_id):
    row = supa.get_itinerary(request.user_id, itinerary_id)
    return JsonResponse(row) if row else _error("not found", 404)


@require_GET
@auth_required
def recent(request):
    return JsonResponse({"recent_trips": cache.get_recent(request.user_id, 10)})


def _client_ip(request) -> str:
    # Behind Render's proxy the real visitor IP is the first entry of X-Forwarded-For.
    fwd = request.headers.get("X-Forwarded-For", "")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "unknown")


@require_POST
def demo_stream(request):
    """Public guest demo: no login, nothing saved. Streams each agent's progress as
    Server-Sent Events so the portfolio page can show the agents working live."""
    prompt = str(_body(request).get("request", "")).strip()
    if not 3 <= len(prompt) <= 500:
        return _error("'request' must be 3 to 500 characters", 400)
    ok, reason = cache.allow_guest_request(_client_ip(request))
    if not ok:
        return _error(reason, 429)

    def events():
        try:
            for event in agents.plan_trip_events(prompt):
                yield f"data: {json.dumps(event)}\n\n"
        except agents.AgentError:
            log.exception("guest demo pipeline failed")
            yield f"data: {json.dumps({'type': 'error', 'error': 'the agents could not finish, please try again'})}\n\n"
        yield 'data: {"type": "done"}\n\n'

    resp = StreamingHttpResponse(events(), content_type="text/event-stream")
    resp["Cache-Control"] = "no-cache"
    resp["X-Accel-Buffering"] = "no"
    return resp
