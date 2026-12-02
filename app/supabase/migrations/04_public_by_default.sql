-- Profiles are public (shown on leaderboards) by default, and every existing
-- profile is switched to public once. People can still go private in
-- Edit profile.
--
-- How to apply: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Run it ONCE: running it again would switch anyone who has since gone
-- private back to public.

alter table profiles alter column is_public set default true;
update profiles set is_public = true where not is_public;
