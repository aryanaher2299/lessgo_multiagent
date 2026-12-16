-- Run once in Supabase dashboard -> SQL Editor.
-- Users are NOT created here: Supabase Auth already keeps them in auth.users.

create table public.itineraries (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users(id) on delete cascade,
  request     text not null,          -- what the user asked for
  destination text,                   -- copied out of the itinerary for easy listing
  itinerary   jsonb not null,         -- the full structured itinerary
  created_at  timestamptz not null default now()
);

create index itineraries_user_created_idx on public.itineraries (user_id, created_at desc);

-- Row level security: a browser holding a user's token can only READ its own rows.
-- Writes happen only through the Django backend (service role key bypasses RLS).
alter table public.itineraries enable row level security;
create policy "users read own itineraries" on public.itineraries
  for select using (auth.uid() = user_id);
