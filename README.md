# LessGO Multi Agent Trip Planner

A Django API where a team of AI agents plans a trip together. A planner agent breaks the request into subtasks, specialist agents work on them in parallel, and a synthesizer agent merges their notes into one validated day by day itinerary with costs.

**Live demo:** [aryanaher2299.github.io/#agents](https://aryanaher2299.github.io/#agents)
**API:** https://lessgo-multiagent-api.onrender.com (free tier, the first request after idle can take about 50 seconds while it wakes up)

## How it works

```
                 trip request
                      |
                 [ Planner ]          decides which specialists are needed and what each one does
                      |
      +-------+-------+-------+-------+
      |       |               |       |
 [ Flights ] [ Hotels ] [ Activities ] [ Budget ]    run in parallel (ThreadPoolExecutor)
      |       |               |       |
      +-------+-------+-------+-------+
                      |
               [ Synthesizer ]        merges notes, resolves conflicts, returns a typed itinerary
                      |
          Supabase (saved trips)  +  Redis (recent trips, rate limits)
```

1. **Planner (orchestrator).** Splits the request into subtasks, one per specialist that is needed. If its plan is unusable, every specialist runs on the raw request instead.
2. **Specialists (workers).** Flights, hotels, activities and budget agents run at the same time, since each one mostly waits on the network. If one fails, the trip still completes with the others.
3. **Synthesizer.** Merges the notes into an `Itinerary` validated by Pydantic (destination, days with morning, afternoon and evening plans, and a cost estimate).
4. **Memory.** Each user's recent trips are kept in Redis and fed back into the prompts, so follow up requests have context.
5. **Storage.** Signed in users have every itinerary saved in Supabase Postgres, protected by row level security.
6. **Live streaming.** The guest demo streams each agent as it starts and finishes over Server Sent Events, so the browser shows the agents working in real time.

Every agent is the same Gemini model (`gemini-3.5-flash-lite` by default) with a different system prompt. One plan is about six model calls.

## Stack

Python 3.12, Django 5, Gunicorn (gthread workers for streaming), Google Gemini (`google-genai`), Pydantic, Supabase (auth and Postgres), Redis, deployed on Render.

## API

All routes are under `/api`.

| Method | Route | Auth | What it does |
| --- | --- | --- | --- |
| GET | `/health` | none | Health check |
| POST | `/auth/signup` | none | Create an account (Supabase auth) |
| POST | `/auth/login` | none | Log in and get an access token |
| POST | `/itineraries` | Bearer token | Run the agents on `{"request": "..."}` and save the itinerary |
| GET | `/itineraries` | Bearer token | List my itineraries |
| GET | `/itineraries/<id>` | Bearer token | Get one itinerary |
| GET | `/recent` | Bearer token | My most recent trips from Redis |
| POST | `/demo/stream` | none | Guest demo, streams agent events, nothing is saved |

Example guest request:

```bash
curl -N -X POST https://lessgo-multiagent-api.onrender.com/api/demo/stream \
  -H "Content-Type: application/json" \
  -d '{"request": "3 days in Montreal on a mid range budget"}'
```

The stream sends events of type `agent_start`, `plan`, `agent_done`, `itinerary`, `error` and `done`.

### Rate limits

* Signed in users: 5 plans per hour.
* Guest demo: 3 plans per visitor per hour and 60 plans per day across all visitors.

Limits live in Redis. If Redis is unreachable the API keeps working without them.

## Run it locally

```bash
cd lessgo_backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in the keys
python manage.py runserver
```

Environment variables (see `lessgo_backend/.env.example`):

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_MODEL` | Model name, for example `gemini-3.5-flash-lite` |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_ANON_KEY` | Supabase anon key, used for user auth |
| `SUPABASE_SERVICE_ROLE_KEY` | Server only key, never send it to a browser |
| `REDIS_URL` | Redis connection string |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` | Django settings |

Before the first run, create the itineraries table by running `lessgo_backend/supabase_schema.sql` in the Supabase SQL editor.

## Deploy

`render.yaml` is a Render blueprint that creates the web service and a free Redis store in one click. Add `GEMINI_API_KEY` and the Supabase values in the Render dashboard after it is created.

## Project layout

```
lessgo_backend/
  api/
    agents.py      planner, specialists, synthesizer
    views.py       HTTP routes and the streaming guest demo
    cache.py       Redis recent trips and rate limits
    supa.py        Supabase auth and storage
    urls.py
  config/          Django settings, urls, wsgi
  supabase_schema.sql
  requirements.txt
render.yaml
```

## Author

Aryan Aher. Portfolio: [aryanaher2299.github.io](https://aryanaher2299.github.io/), GitHub: [aryanaher2299](https://github.com/aryanaher2299)
