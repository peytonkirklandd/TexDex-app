"""Monthly bounties: three species a month that are worth extra XP.

How the three are picked (the same for every user, all month):
  1. Only species recorded somewhere in Texas in this month's season, so
     every bounty can actually be found right now.
  2. Never protected or venomous species: we don't want anyone disturbing an
     endangered animal, or walking up to a rattlesnake, for points.
  3. One common, one uncommon and one rare (by the species' most common tier
     anywhere in Texas that season): one easy, one medium, one challenge.
     If a tier has no candidates, the slot is filled from any candidate.
  4. The choice uses a random generator seeded with the year and month.
     The same seed always gives the same "random" picks, so every user and
     every server restart agrees, and nothing has to be stored.

The bonus: a bounty catch earns that tier's new-species XP on top of the
normal XP. So a first-ever catch of a bounty is double XP, and a species you
already had still earns a real bonus. It is paid once per species per month:
the second bounty catch of the same animal in the same month gets no bonus.
"""
from __future__ import annotations

import random
from datetime import date
from functools import lru_cache

from data_engine.rarity import SEASON_BY_MONTH

from .game import XP_NEW_SPECIES

BOUNTY_TIERS = ["common", "uncommon", "rare"]
TIER_ORDER = ["common", "uncommon", "rare", "very_rare"]


def season_tiers(dex, season: str) -> dict:
    """{species_id: most common tier anywhere in Texas this season}."""
    best = {}
    for (species_id, _region), by_season in dex.rarity.items():
        tier = by_season.get(season)
        if tier and (species_id not in best or TIER_ORDER.index(tier) < TIER_ORDER.index(best[species_id])):
            best[species_id] = tier
    return best


@lru_cache(maxsize=32)  # the picks never change within a month, so work them out once
def bounties_for(dex, year: int, month: int) -> tuple:
    """((species_id, tier, bonus_xp), ...) for that month, at most 3."""
    tiers = season_tiers(dex, SEASON_BY_MONTH[month])
    candidates = {sid: tier for sid, tier in tiers.items()
                  if not dex.species[sid]["protected"] and not dex.species[sid]["venomous"]}
    rng = random.Random(f"texdex-bounty-{year}-{month:02d}")
    picks = []
    for wanted in BOUNTY_TIERS:
        taken = {sid for sid, _tier, _xp in picks}
        # sorted() so the pool is in the same order every time; a set or
        # dict order could differ and change the "random" pick.
        pool = sorted(sid for sid, tier in candidates.items() if tier == wanted and sid not in taken)
        if not pool:
            pool = sorted(sid for sid in candidates if sid not in taken)
        if pool:
            sid = rng.choice(pool)
            picks.append((sid, candidates[sid], XP_NEW_SPECIES[candidates[sid]]))
    return tuple(picks)


def claimed_this_month(species_id: str, catches: list[dict], today: date) -> bool:
    """Has this user already caught species_id this calendar month?
    caught_at is stored as text starting "YYYY-MM-", so a prefix match works.
    (Both caught_at and date.today() are UTC on the server.)"""
    this_month = f"{today.year}-{today.month:02d}"
    return any(c["species_id"] == species_id and c["caught_at"].startswith(this_month) for c in catches)


def bonus_xp(dex, species_id: str, catches_before: list[dict], today: date) -> int:
    """Extra XP for catching species_id today. catches_before = the user's
    catches BEFORE this one (used for the once-per-month rule)."""
    for sid, _tier, bonus in bounties_for(dex, today.year, today.month):
        if sid == species_id:
            return 0 if claimed_this_month(species_id, catches_before, today) else bonus
    return 0
