"""Leaderboards: overall, and for one region at a time.

Only PUBLIC profiles take part (a profile is private until its owner turns
"show me on leaderboards" on). The rows come from store.public_catches(),
which already leaves private profiles out, so this file never sees them.

Three ways to rank, all worked out from catches (nothing extra is stored):
  xp       total XP. On a region board: the XP earned from catches made
           in that region.
  species  how many different species.
  rarest   the rarest tier caught (very rare beats rare beats ...).
Ties are broken by the other numbers (more XP, then more species), then
alphabetically by username, so the order is always the same.
"""
from __future__ import annotations

SORTS = ["xp", "species", "rarest"]
TIER_ORDER = ["common", "uncommon", "rare", "very_rare"]  # rarest last
TOP = 50  # rows shown; enough for a class, short enough to scroll


def build(rows: list[dict], dex, region: str | None = None, sort: str = "xp",
          me: str | None = None) -> dict:
    """rows: from store.public_catches(). region: a region code, or None for
    all of Texas. me: the viewer's username, to mark their own row.
    Returns {"entries": [... top 50 ...], "mine": your row or None}."""
    if sort not in SORTS:
        sort = "xp"
    people: dict[str, dict] = {}
    for row in rows:
        if region and row["region"] != region:
            continue  # a region board only counts catches made in that region
        person = people.setdefault(row["username"], {
            "username": row["username"], "display_name": row["display_name"],
            "avatar": row["avatar"], "profile_photo": row["profile_photo"],
            "xp": 0, "species_ids": set(), "best": None})
        person["xp"] += row["xp"]
        person["species_ids"].add(row["species_id"])
        sp = dex.species.get(row["species_id"])
        if sp is None:
            continue
        # The rarest find: highest tier, and among equals the lower Dex number.
        key = (TIER_ORDER.index(row["tier"]) if row["tier"] in TIER_ORDER else 0, -sp["number"])
        if person["best"] is None or key > person["best"][0]:
            person["best"] = (key, {"common_name": sp["common_name"], "tier": row["tier"]})

    def rank_key(p):
        species = len(p["species_ids"])
        rarity = p["best"][0][0] if p["best"] else -1
        main = {"xp": (p["xp"], species, rarity),
                "species": (species, p["xp"], rarity),
                "rarest": (rarity, p["xp"], species)}[sort]
        # Negative numbers so the biggest comes first; username breaks ties.
        return tuple(-n for n in main) + (p["username"],)

    ordered = sorted(people.values(), key=rank_key)
    entries = []
    for rank, p in enumerate(ordered, start=1):
        entries.append({
            "rank": rank, "username": p["username"], "display_name": p["display_name"],
            "avatar": p["avatar"], "profile_photo": p["profile_photo"],
            "xp": p["xp"], "species": len(p["species_ids"]),
            "rarest": p["best"][1] if p["best"] else None,
            "you": p["username"] == me,
        })
    mine = next((e for e in entries if e["you"]), None)
    return {"entries": entries[:TOP], "mine": mine, "total": len(entries)}
