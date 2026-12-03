// AstroBench voting site schema. Idempotent: safe to apply on every deploy.
// Kept as a TS constant (not a .sql file) so it bundles with the app and runs from plain Node scripts.
export const SCHEMA_SQL = `
create table if not exists sessions (
  id          uuid primary key,
  created_at  timestamptz not null default now(),
  pool        text not null,
  ip_hash     text not null,
  -- matchups[i] is {target, leftId, rightId}
  matchups    jsonb not null,
  shown_at    timestamptz[] not null default '{}'
);

create table if not exists votes (
  session_id  uuid not null,
  idx         int not null,
  target      text not null,
  model_left  text not null,
  model_right text not null,
  choice      text not null check (choice in ('left', 'right', 'skip')),
  pool        text not null,
  fast        boolean not null,
  ip_hash     text not null,
  voted_at    timestamptz not null default now(),
  primary key (session_id, idx)
);

create index if not exists votes_ip_hash_voted_at on votes (ip_hash, voted_at);
create index if not exists sessions_ip_created on sessions (ip_hash, created_at);

create table if not exists ratings (
  computed_at timestamptz not null default now(),
  payload     jsonb not null
);
`;
