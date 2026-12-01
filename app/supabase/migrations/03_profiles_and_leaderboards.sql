-- Public/private profiles, profile pictures and leaderboards. For a Supabase
-- project set up BEFORE these features. (A new project gets them from schema.sql.)
--
-- How to apply: Supabase dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to run twice.

alter table profiles add column if not exists is_public boolean not null default false;
alter table profiles add column if not exists profile_photo text not null default '';
alter table profiles drop constraint if exists profile_photo_size;
alter table profiles add constraint profile_photo_size check (length(profile_photo) <= 40000);

create or replace view leaderboard_catches with (security_invoker = false) as
    select p.username, p.display_name, p.avatar, p.profile_photo,
           c.species_id, c.region, c.tier, c.xp
    from catches c join profiles p on p.id = c.user_id
    where p.is_public;
revoke all on leaderboard_catches from anon, public;
grant select on leaderboard_catches to authenticated;
