"""The Dex: every species, which regions it lives in, how rare it is there,
and which ones a user has caught.

Loads the species list and rarity table once (the CSV formats in
docs/interface.md). A user's collection is worked out from their catches
each time it is asked for; nothing about "caught or not" is stored here.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .danger import danger_for

# Rarest last. Used to pick "the most common tier" when a species has
# several tiers across seasons.
TIER_ORDER = ["common", "uncommon", "rare", "very_rare"]
TIER_LABELS = {"common": "Common", "uncommon": "Uncommon", "rare": "Rare", "very_rare": "Very Rare"}
SEASONS = ["spring", "summer", "fall", "winter"]

# The 12 EPA Level III ecoregions that touch Texas, west to east-ish, plus
# the data engine's code for Gulf and bay water. Names are EPA's; the
# colours and one-line descriptions are ours. A region code that is not in
# this table still works: it is shown under its code with a neutral colour.
REGION_INFO = {
    "23": ("Arizona/New Mexico Mountains", "Sky-island peaks of the Guadalupes", "#8a7a9a"),
    "24": ("Chihuahuan Deserts", "Big Bend country: desert, canyon, yucca", "#c98e5a"),
    "25": ("High Plains", "The Llano Estacado: flat, windy, wide open", "#d2b46a"),
    "26": ("Southwestern Tablelands", "Red canyons and caprock of the Panhandle", "#b5694a"),
    "27": ("Central Great Plains", "Rolling mesquite and red-dirt prairie", "#b9a878"),
    "29": ("Cross Timbers", "Post-oak woods and tallgrass in between", "#8f9a5a"),
    "30": ("Edwards Plateau", "The Hill Country: limestone, springs, caves", "#6f8f6a"),
    "31": ("Southern Texas Plains", "Thorn-scrub brush country", "#c2a24e"),
    "32": ("Texas Blackland Prairies", "Deep black soil, the last tallgrass", "#7d8fa3"),
    "33": ("East Central Texas Plains", "Post-oak savanna", "#8fae9a"),
    "34": ("Western Gulf Coastal Plain", "Marsh, bay and barrier island", "#6aa3a8"),
    "35": ("South Central Plains", "The Piney Woods", "#4f7a58"),
    "outside_land": ("Gulf & Coastal Waters", "Open water, bays and surf", "#5f86a8"),
}

# How scientific class names are grouped into the filter buttons. A class
# that is not listed here is NOT dropped: it gets its own button named after
# the class (see group_for_class).
CLASS_GROUPS = {
    "Aves": ("birds", "Birds", "🐦"),
    "Mammalia": ("mammals", "Mammals", "🦌"),
    # GBIF splits reptiles into these orders-as-classes; people think "reptiles".
    "Reptilia": ("reptiles", "Reptiles", "🦎"),
    "Squamata": ("reptiles", "Reptiles", "🦎"),
    "Testudines": ("reptiles", "Reptiles", "🦎"),
    "Crocodylia": ("reptiles", "Reptiles", "🦎"),
    "Amphibia": ("amphibians", "Amphibians", "🐸"),
    "Actinopterygii": ("fish", "Fish", "🐟"),
    "Petromyzonti": ("fish", "Fish", "🐟"),          # lampreys: fish to everyone but a taxonomist
    "Elasmobranchii": ("sharks_rays", "Sharks & Rays", "🦈"),
    "Holocephali": ("sharks_rays", "Sharks & Rays", "🦈"),  # chimaeras
}
GROUP_ORDER = ["birds", "mammals", "reptiles", "amphibians", "fish", "sharks_rays"]


def group_for_class(animal_class: str) -> tuple[str, str, str]:
    """(key, label, icon) of the filter button for a scientific class."""
    if animal_class in CLASS_GROUPS:
        return CLASS_GROUPS[animal_class]
    name = animal_class or "Other"
    return (name.lower(), name, "🐾")


def region_info(code: str) -> dict:
    name, blurb, color = REGION_INFO.get(code, (f"Region {code}", "", "#8a8fa8"))
    return {"code": code, "name": name, "blurb": blurb, "color": color}


# Our own short descriptions and fun facts, written from each species'
# Wikipedia article (see app/content/fetch_wikipedia.py and
# docs/data-sources-log.md). Keyed by species_id; a species without a row
# simply shows no description.
SPECIES_TEXT = Path(__file__).resolve().parent / "content" / "species_text.csv"
RELATED_MAX = 4
LONG_TEXT = ("description", "fun_fact", "source")


def _read_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class Dex:
    def __init__(self, species_csv, rarity_csv, groups_csv=None, text_csv=SPECIES_TEXT):
        text = {}
        if text_csv and Path(text_csv).is_file():
            text = {row["species_id"]: row for row in _read_csv(text_csv)}
        groups = {}
        if groups_csv and Path(groups_csv).is_file():
            groups = {row["species_id"]: row for row in _read_csv(groups_csv)}

        # Species keep the order of the file. The position is the Dex number.
        self.species: dict[str, dict] = {}
        for number, row in enumerate(_read_csv(species_csv), start=1):
            extra = groups.get(row["species_id"], {})
            key, label, default_icon = group_for_class(extra.get("animal_class", ""))
            self.species[row["species_id"]] = {
                "species_id": row["species_id"],
                "number": number,
                "common_name": row["common_name"],
                "scientific_name": row["scientific_name"],
                "family": row["family"],
                "animal_class": extra.get("animal_class", ""),
                "group": key,
                "group_label": label,
                "icon": extra.get("icon") or default_icon,
                "protected": row["protected"] == "yes",
                "venomous": row["venomous"] == "yes",
                # Non-venom dangers (alligators, bears, rabies carriers, ...),
                # from the app's own list in danger.py. Venomous species keep
                # their venom warning instead, so nobody gets two.
                "danger": None if row["venomous"] == "yes" else danger_for(row["scientific_name"], row["family"]),
                "description": text.get(row["species_id"], {}).get("description", ""),
                "fun_fact": text.get(row["species_id"], {}).get("fun_fact", ""),
                # Credit for the Wikipedia article the text was written from.
                "source": ({"title": text[row["species_id"]]["source_title"],
                            "url": text[row["species_id"]]["source_url"]}
                           if row["species_id"] in text else None),
            }

        # rarity[(species_id, region)] = {season: tier}
        self.rarity: dict[tuple[str, str], dict[str, str]] = {}
        for row in _read_csv(rarity_csv):
            if row["species_id"] in self.species:
                self.rarity.setdefault((row["species_id"], row["region"]), {})[row["season"]] = (
                    row["rarity_tier"])

        # Regions in our preferred order, then any unknown codes alphabetically.
        seen = {region for _species, region in self.rarity}
        known = [code for code in REGION_INFO if code in seen]
        self.regions = known + sorted(seen - set(known))

        # Each species' most common tier anywhere in Texas, worked out once
        # here. With over a thousand species, searching the whole rarity
        # table again for every card made the Dex page slow.
        self.statewide_tier: dict[str, str] = {}
        for (species_id, _region), by_season in self.rarity.items():
            for tier in by_season.values():
                best = self.statewide_tier.get(species_id)
                if best is None or TIER_ORDER.index(tier) < TIER_ORDER.index(best):
                    self.statewide_tier[species_id] = tier

    # ---------- rarity lookups ----------

    def regions_of(self, species_id: str) -> list[str]:
        return [r for r in self.regions if (species_id, r) in self.rarity]

    def tier(self, species_id: str, region: str | None = None, season: str | None = None) -> str:
        """Rarity tier to show for a species.

        Tries the most specific answer first and falls back step by step:
        this region + this season, then this region in any season, then
        anywhere in Texas. Where several tiers apply we show the most common
        one, so a species is never labelled rarer than it is at its best time.
        A species with no rarity rows at all is shown as "uncommon".
        """
        if region and (species_id, region) in self.rarity:
            by_season = self.rarity[(species_id, region)]
            if season in by_season:
                return by_season[season]
            return min(by_season.values(), key=TIER_ORDER.index)
        return self.statewide_tier.get(species_id, "uncommon")

    # ---------- the Dex page ----------

    def view(self, catches: list[dict], region: str | None = None, group: str | None = None,
             season: str | None = None) -> dict:
        """Everything the Dex tab needs for one user and one set of filters.

        catches: that user's rows from the catches table.
        region / group: None means "no filter". With no filters at all the
        result is every species, starting from number 1.
        season: only used together with a region. It narrows the list to
        species recorded in that region in that season ("near you this
        fall") and sorts the most common first, because those are the ones
        the user is most likely to actually see.
        """
        if not region or season not in SEASONS:
            season = None
        # Collection = which species appear in the catches. Keep each
        # species' first catch (for the date) and latest catch (for the photo).
        caught: dict[str, dict] = {}
        for c in catches:  # oldest first
            entry = caught.setdefault(c["species_id"], {"count": 0, "first": c["caught_at"], "region": ""})
            entry["count"] += 1
            entry["photo_id"] = c["id"]
            # The card's border colour: the region of the first catch that
            # HAS a region (a catch with no location doesn't decide it).
            if not entry["region"] and c["region"]:
                entry["region"] = c["region"]

        def in_region(sid, code):
            return (sid, code) in self.rarity

        def in_scope(sid):
            """Inside the region (and season) filter, ignoring the group."""
            if not region:
                return True
            if season:
                return season in self.rarity.get((sid, region), {})
            return in_region(sid, region)

        entries = []
        for sid, sp in self.species.items():
            if not in_scope(sid):
                continue
            if group and sp["group"] != group:
                continue
            mine = caught.get(sid)
            entries.append({
                # Long text stays out of the list (1,000+ species); the "i"
                # popover and species page fetch it for one species at a time.
                **{k: v for k, v in sp.items() if k not in LONG_TEXT},
                "tier": self.tier(sid, region, season),
                "caught": mine is not None,
                "catch_count": mine["count"] if mine else 0,
                "first_caught": mine["first"] if mine else None,
                "photo_id": mine["photo_id"] if mine else None,
                "first_region": region_info(mine["region"]) if mine and mine["region"] else None,
            })

        # Counts for the region tabs respect the group filter, and counts for
        # the group buttons respect the region filter, so the numbers on the
        # buttons always match what tapping them would show.
        region_tabs = []
        for code in self.regions:
            ids = [sid for sid, sp in self.species.items()
                   if in_region(sid, code) and (not group or sp["group"] == group)]
            region_tabs.append({**region_info(code), "total": len(ids),
                                "caught": sum(1 for sid in ids if sid in caught)})

        if season:
            # Most common first; Dex number breaks ties so the order is stable.
            entries.sort(key=lambda e: (TIER_ORDER.index(e["tier"]), e["number"]))

        group_tabs = {}
        for sid, sp in self.species.items():
            if not in_scope(sid):
                continue
            tab = group_tabs.setdefault(sp["group"], {
                "key": sp["group"], "label": sp["group_label"],
                "icon": group_for_class(sp["animal_class"])[2], "total": 0, "caught": 0})
            tab["total"] += 1
            tab["caught"] += sid in caught
        ordered = [group_tabs[k] for k in GROUP_ORDER if k in group_tabs]
        ordered += [tab for key, tab in sorted(group_tabs.items()) if key not in GROUP_ORDER]

        return {
            "entries": entries,
            "regions": region_tabs,
            "groups": ordered,
            "season": season,
            "total": len(self.species),
            "caught": sum(1 for sid in self.species if sid in caught),
        }

    def still_to_find(self, catches: list[dict], region: str, season: str, limit: int = 5) -> list[dict]:
        """The commonest species recorded in this region this season that
        the user hasn't caught yet: the ones they're most likely to find
        next. Reuses the Dex's "near you this season" list, which is
        already sorted most common first."""
        entries = self.view(catches, region=region, season=season)["entries"]
        return [e for e in entries if not e["caught"]][:limit]

    def compare(self, a_id: str, b_id: str) -> dict | None:
        """Two species side by side: each one's facts, plus one row per
        region where EITHER lives, with both species' tier for each season.
        None if either species is unknown."""
        a, b = self.detail(a_id), self.detail(b_id)
        if a is None or b is None:
            return None
        # {region code: {season: tier}} for each, taken out of the details
        # because the combined rows below replace them.
        a_where = {r["code"]: r["seasons"] for r in a.pop("regions")}
        b_where = {r["code"]: r["seasons"] for r in b.pop("regions")}
        empty = {s: None for s in SEASONS}
        rows = [{**region_info(code), "a": a_where.get(code, empty), "b": b_where.get(code, empty)}
                for code in self.regions if code in a_where or code in b_where]
        return {"a": a, "b": b, "regions": rows,
                "shared_regions": sum(1 for code in a_where if code in b_where)}

    def detail(self, species_id: str) -> dict | None:
        """One species page: where it lives and how rare it is each season."""
        sp = self.species.get(species_id)
        if sp is None:
            return None
        where = []
        for code in self.regions_of(species_id):
            by_season = self.rarity[(species_id, code)]
            where.append({**region_info(code),
                          "seasons": {s: by_season.get(s) for s in SEASONS}})
        return {**sp, "tier": self.tier(species_id), "regions": where,
                "related": self.related(species_id)}

    def related(self, species_id: str) -> list[dict]:
        """Up to RELATED_MAX close relatives on our list: same genus first
        (the first word of the scientific name), then same family. In Dex
        order, so the list is always the same."""
        sp = self.species[species_id]
        genus = sp["scientific_name"].split()[0]
        same_genus, same_family = [], []
        for other in self.species.values():
            if other["species_id"] == species_id:
                continue
            if other["scientific_name"].split()[0] == genus:
                same_genus.append((other, "Same genus"))
            elif other["family"] and other["family"] == sp["family"]:
                same_family.append((other, "Same family"))
        return [{"species_id": o["species_id"], "number": o["number"], "common_name": o["common_name"],
                 "scientific_name": o["scientific_name"], "icon": o["icon"], "why": why}
                for o, why in (same_genus + same_family)[:RELATED_MAX]]
