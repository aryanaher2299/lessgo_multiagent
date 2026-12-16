"""Supabase: login (Supabase Auth) and itinerary storage (Postgres through the Supabase client)."""
from functools import lru_cache

from django.conf import settings
from supabase import create_client

TABLE = "itineraries"


class AuthError(Exception):
    pass


def _auth_client():
    # A fresh anon-key client per call: sign_in stores the session ON the client,
    # so sharing one client across requests would leak one user's session into another's.
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_ANON_KEY)


@lru_cache
def _db():
    # Service role key = server only, bypasses row level security.
    # Because of that, every query below MUST filter by user_id itself.
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)


def _session_payload(res) -> dict:
    s = res.session
    return {
        "user": {"id": res.user.id, "email": res.user.email} if res.user else None,
        "access_token": s.access_token if s else None,   # None if email confirmation is on
        "refresh_token": s.refresh_token if s else None,
    }


def sign_up(email: str, password: str) -> dict:
    try:
        return _session_payload(_auth_client().auth.sign_up({"email": email, "password": password}))
    except Exception as e:
        raise AuthError(str(e)) from e


def login(email: str, password: str) -> dict:
    try:
        # MEMORIZE: returns a session whose access_token (a JWT) the frontend sends as 'Authorization: Bearer ...'
        return _session_payload(_auth_client().auth.sign_in_with_password({"email": email, "password": password}))
    except Exception as e:
        raise AuthError(str(e)) from e


def verify_token(token: str) -> str | None:
    """Returns the user's id if the token is valid, else None.
    Costs one network call per request; in production verify the JWT locally to avoid that."""
    try:
        res = _auth_client().auth.get_user(token)  # MEMORIZE: asks Supabase who owns this token
    except Exception:
        return None
    return res.user.id if res and res.user else None


def save_itinerary(user_id: str, request_text: str, itinerary: dict) -> dict:
    row = {
        "user_id": user_id,
        "request": request_text,
        "destination": itinerary.get("destination"),
        "itinerary": itinerary,
    }
    return _db().table(TABLE).insert(row).execute().data[0]


def list_itineraries(user_id: str, limit: int = 20) -> list[dict]:
    res = (
        _db().table(TABLE)
        .select("id, destination, request, created_at")
        .eq("user_id", user_id)  # MEMORIZE: the ownership filter. Without it any user could read any row.
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return res.data


def get_itinerary(user_id: str, itinerary_id) -> dict | None:
    res = (
        _db().table(TABLE).select("*")
        .eq("id", str(itinerary_id))
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None
