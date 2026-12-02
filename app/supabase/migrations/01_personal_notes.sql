-- Personal notes on catches. For a Supabase project that was set up BEFORE
-- notes existed. (A new project gets all of this from schema.sql.)
--
-- How to apply: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to run twice.

alter table catches add column if not exists notes text not null default '';

-- Of a catch, only the note can ever be changed.
grant update (notes) on catches to authenticated;

-- ...and only on your own catches.
drop policy if exists "own catches: notes" on catches;
create policy "own catches: notes" on catches for update to authenticated
    using (auth.uid() = user_id) with check (auth.uid() = user_id);
