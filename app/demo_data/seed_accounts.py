"""Make a few made-up accounts with catches, so the shared map has
"another ranger" pins for a demo.

    python -m app.demo_data.seed_accounts              # local SQLite file
    python -m app.demo_data.seed_accounts --supabase   # the Supabase project in .env

Why it goes through CatchFlow.confirm_catch: that is the exact code a real
catch goes through, so rarity tier, XP and (most importantly) the blurring of
protected species' locations are worked out the same way. A seeded protected
species is never stored at its exact spot either (CLAUDE.md rule 6).

Why --supabase must be typed out: seeded catches show up on everyone's map.
That is the point for a demo, but it should never happen by accident against
the live project. Without the flag the script refuses to touch Supabase.

Everything here is made up (CLAUDE.md rule 5): usernames start with "demo_",
the password is a throwaway, and the "photos" are generated noise. Running
the script twice is safe: accounts that already exist are skipped.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import random
import tempfile
from pathlib import Path

from flask import Flask, g
from PIL import Image

from app import store as sqlite_store, supabase_store
from app.catch import CatchFlow
from app.config import load_config
from app.dex import Dex

PASSWORD = "demo-password-not-real"  # made up; the same for every demo account

# (username, display name, home area). Each account's catches are scattered
# around its home area, so pins land across several ecoregions.
ACCOUNTS = [
    ("demo_hill_country", "Hill Country Hiker", (30.27, -97.74)),   # Austin
    ("demo_big_bend", "Desert Rat", (29.25, -103.25)),              # Big Bend
    ("demo_piney_woods", "Piney Woods Birder", (31.33, -94.73)),    # Lufkin
    ("demo_coastal", "Coastal Wader", (27.80, -97.40)),             # Corpus Christi
    ("demo_panhandle", "Panhandle Rambler", (35.22, -101.83)),      # Amarillo
]
SCATTER_DEGREES = 0.6  # each catch lands up to this far from home (about 65 km)


def fake_photo(rng: random.Random) -> bytes:
    """A small noise image. Random content gives every photo its own hash,
    so the duplicate-photo check treats each as a new picture."""
    image = Image.effect_noise((320, 240), 60 + rng.random() * 30).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=80)
    return buffer.getvalue()


def pick_species(flow: CatchFlow, dex: Dex, region: str, rng: random.Random) -> str:
    """A species that the rarity table says lives in this region, so the map
    looks believable. Falls back to any species when the region has no rows
    (no region file, or a point over water)."""
    here = sorted(sid for sid in dex.species if (sid, region) in dex.rarity)
    return rng.choice(here or sorted(dex.species))


def seed(config: dict, use_supabase: bool, catches_each: int = 8, rng_seed: int = 7) -> dict:
    """Create the accounts and their catches. Returns {"created": [...], "skipped": [...]}."""
    if use_supabase:
        if not (config.get("supabase_url") and config.get("supabase_key")):
            raise SystemExit("--supabase given, but SUPABASE_URL / SUPABASE_ANON_KEY are not set in .env.")
        store = supabase_store
        db = supabase_store.SupabaseDB(config["supabase_url"].rstrip("/"), config["supabase_key"])
    else:
        store = sqlite_store
        db = config["db_path"]
        Path(db).parent.mkdir(parents=True, exist_ok=True)
    store.init_db(db)

    dex = Dex(config["species_csv"], config["rarity_csv"], config["groups_csv"])
    flow = CatchFlow(config, dex, storage=store, db=db)
    rng = random.Random(rng_seed)  # fixed seed: the same run gives the same demo
    result = {"created": [], "skipped": []}

    # supabase_store reads the logged-in user's token from Flask's `g`, which
    # only exists inside a request. A throwaway app gives us one.
    with Flask(__name__).test_request_context(), tempfile.TemporaryDirectory() as tmp:
        for username, display_name, (home_lat, home_lon) in ACCOUNTS:
            session = store.sign_up(db, username, PASSWORD, display_name)
            if session is None:
                result["skipped"].append(username)  # already there from an earlier run
                continue
            g.access_token = session["token"]
            user_id = session["user_id"]
            # Public, so the demo leaderboards have people on them.
            store.update_profile(db, user_id, display_name, "🤠", True, "")
            for _ in range(catches_each):
                lat = home_lat + rng.uniform(-SCATTER_DEGREES, SCATTER_DEGREES)
                lon = home_lon + rng.uniform(-SCATTER_DEGREES, SCATTER_DEGREES)
                species_id = pick_species(flow, dex, flow.region_at(lat, lon), rng)
                photo = fake_photo(rng)
                photo_file = Path(tmp) / f"{username}_{rng.getrandbits(32):08x}.jpg"
                photo_file.write_bytes(photo)
                if not use_supabase:
                    # The SQLite store keeps photos on disk, so put this one
                    # where real ones go (Supabase uploads it and deletes ours).
                    folder = Path(config["photo_dir"]) / str(user_id)
                    folder.mkdir(parents=True, exist_ok=True)
                    photo_file = photo_file.replace(folder / photo_file.name)
                # The same two steps as a real catch: a pending ID with the
                # "model's guesses", then the user confirming one of them.
                pending_id = store.add_pending(db, user_id, str(photo_file),
                                               hashlib.sha256(photo).hexdigest(), lat, lon,
                                               [{"species_id": species_id, "confidence": 0.9}])
                flow.confirm_catch(user_id, pending_id, species_id)
            result["created"].append(username)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--supabase", action="store_true",
                        help="write to the Supabase project in .env (shows on everyone's map)")
    parser.add_argument("--catches", type=int, default=8, help="catches per account (default 8)")
    args = parser.parse_args()
    result = seed(load_config(), args.supabase, args.catches)
    print(f"Created: {', '.join(result['created']) or 'none'}")
    if result["skipped"]:
        print(f"Already existed, left alone: {', '.join(result['skipped'])}")
    print(f'Log in as any of them with the password "{PASSWORD}".')


if __name__ == "__main__":
    main()
