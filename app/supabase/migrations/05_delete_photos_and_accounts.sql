-- Lets people delete their own photos and their whole account.
--
-- How to apply: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to run twice.

-- Delete your own catches (and only your own).
drop policy if exists "own catches: delete" on catches;
create policy "own catches: delete" on catches for delete to authenticated
    using (auth.uid() = user_id);

-- Delete your own photos from the private bucket (your folder only).
drop policy if exists "own photos: delete" on storage.objects;
create policy "own photos: delete" on storage.objects for delete to authenticated
    using (bucket_id = 'photos' and (storage.foldername(name))[1] = auth.uid()::text);

-- Delete your own account. A logged-in user can't delete from auth.users
-- directly, so this function does it for them ("security definer" runs it
-- with the table owner's rights), and only ever for auth.uid(), the caller.
-- The profile and its catches go too: both are "on delete cascade".
-- The app deletes the photos in Storage first, while the user can still.
create or replace function public.delete_my_account() returns void
language sql security definer set search_path = '' as $$
    delete from auth.users where id = auth.uid();
$$;
revoke all on function public.delete_my_account() from public, anon;
grant execute on function public.delete_my_account() to authenticated;
