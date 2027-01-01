-- Adds the optional "uploaded by" name to an existing Direct Downloader library.
-- ---------------------------------------------------------------------------
-- HOW TO USE: open your Supabase project -> SQL Editor -> New query,
-- paste this whole file and press Run. Safe to run more than once.
-- (New installs can ignore this: supabase_setup.sql already includes the column.)
-- ---------------------------------------------------------------------------

alter table public.library_items
    add column if not exists uploader text not null default 'Anonymous';

-- Videos downloaded before this change show up as "Anonymous".
notify pgrst, 'reload schema';
