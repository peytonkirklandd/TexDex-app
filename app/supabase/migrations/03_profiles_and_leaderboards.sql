-- Public/private profiles and leaderboards. For a Supabase project set up
-- BEFORE these features. (A new project gets them from schema.sql.)
--
-- How to apply: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to run twice.

alter table profiles add column if not exists is_public boolean not null default false;

-- drop + create (not "create or replace"): Postgres can't remove a column
-- from a view in place, and an earlier draft of this view had one more.
drop view if exists leaderboard_catches;
create view leaderboard_catches with (security_invoker = false) as
    select p.username, p.display_name, p.avatar,
           c.species_id, c.region, c.tier, c.xp
    from catches c join profiles p on p.id = c.user_id
    where p.is_public;
revoke all on leaderboard_catches from anon, public;
grant select on leaderboard_catches to authenticated;

-- An earlier draft added profile pictures; they were dropped before release.
alter table profiles drop constraint if exists profile_photo_size;
alter table profiles drop column if exists profile_photo;
