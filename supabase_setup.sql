-- Community library setup for Direct Downloader (Supabase)
-- ---------------------------------------------------------------------------
-- HOW TO USE: open your Supabase project -> SQL Editor -> New query,
-- paste this whole file and press Run. It is safe to run more than once.
-- ---------------------------------------------------------------------------

-- 1. One row per video in the library.
create table if not exists public.library_items (
    id uuid primary key default gen_random_uuid(),
    title text not null,
    quality text not null default 'best',
    size_bytes bigint not null default 0,
    file_hash text not null unique,          -- sha256 of the file: blocks duplicates
    storage_path text not null,              -- where the file sits in the bucket
    source text not null default 'app',
    uploader text not null default 'Anonymous', -- optional name typed in the app
    likes integer not null default 0,
    created_at timestamptz not null default now()
);

-- 2. Lock the table. RLS with no policies means the public anon key can read
--    or write nothing; only the backend (service_role key) gets through.
alter table public.library_items enable row level security;
revoke all on table public.library_items from anon, authenticated;

-- 3. One "like" = +1, counted inside the database so two people liking at the
--    same moment never lose a like. Returns the new total, or null when the
--    item does not exist.
create or replace function public.like_library_item(item_id uuid)
returns integer
language sql
security definer
set search_path = public
as $$
    update public.library_items
       set likes = likes + 1
     where id = item_id
    returning likes;
$$;

revoke all on function public.like_library_item(uuid) from public, anon, authenticated;
grant execute on function public.like_library_item(uuid) to service_role;

-- 4. Private storage bucket for the video files (1 GB free on Supabase).
insert into storage.buckets (id, name, public)
values ('videos', 'videos', false)
on conflict (id) do nothing;

-- 5. Tell the API to pick up the new table and function right away.
notify pgrst, 'reload schema';
