-- "First logged in [region] by @user". For a Supabase project set up BEFORE
-- this feature. (A new project gets it from schema.sql.)
--
-- How to apply: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to run twice.

create or replace view first_logged with (security_invoker = false) as
    select distinct on (c.species_id, c.region)
           c.species_id, c.region, p.username, c.caught_at
    from catches c join profiles p on p.id = c.user_id
    where c.region <> ''
    order by c.species_id, c.region, c.caught_at, c.id;
revoke all on first_logged from anon, public;
grant select on first_logged to authenticated;
