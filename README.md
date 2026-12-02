# TexDex

Photograph a wild animal in Texas, get an AI identification (BioCLIP 2) boosted by what lives in that region this month, and fill your Dex.

**Live app:** https://texdex-732605669375.us-central1.run.app (open it on a phone; sign up with a **made-up** username and password). After a quiet spell the server is asleep, and the first visit takes about 3 minutes before photos can be identified.

## What the app does

Styled as a naturalist's field journal. Four tabs along the bottom:

1. **Catch** (camera icon). Opens the rear camera. If the camera won't open, you can upload a photo instead, but only an original camera photo taken in the last 7 days: the app reads the photo's camera details (EXIF) and refuses web downloads and screenshots. Before an upload you choose where it was taken: your current location (the default), the location saved in the photo, or a pin dropped on a map of Texas. The app checks the photo is usable (not blurry, too dark, or too far away, and says why in plain words if it is), then shows the model's top 3 guesses. You confirm one and it is saved. The same photo can't be saved twice.
2. **Dex** (book icon). Opens on "Likely near you this season" when the phone shares its location, or all of Texas when it doesn't. Pick any of the 12 EPA Level III ecoregions plus Gulf waters, and filter by animal group (birds, mammals, reptiles, amphibians, fish, sharks and rays). Search by name, and sort by suggested order (your collection first), name, number, rarity or type (either direction). Long lists are shown 100 to a page, with a page-number picker to jump straight to any page. Each animal is a card: your photo if you have caught it, a faint sketch if not, framed in the colour of the region where you first caught it, with a small warning mark if it is venomous and a bonus tag if it is a bounty this month. At the top are this month's 3 bounties: one common, one uncommon and one rare species that are in season (never protected or venomous), each worth bonus XP once that month. A species page can be compared side by side with any other. Species pages show name, the XP it is worth to you (plus any bounty bonus), rarity by region and season, a warning with first-aid steps for venomous species, your private notes on each photo (each photo can be deleted; XP and badges are then worked out again from the photos left), and who logged the species first in each region. That first-logged line is the one place another user's username appears: it shows the region and date only, never the location, photo or notes.
3. **Map**. Texas drawn by ecoregion with a pin for every catch that had a location, yours and other people's. Other people's pins show only what was seen and roughly where (rounded to about 1 km): no names, no photos. Protected species are only ever pinned to a rough 25 km area.
4. **Profile**. Level, XP, daily streak (days in a row with a catch, counted in Texas time), stamps (badges, including streak and seasonal ones), progress per animal group, latest entries. Your picture is a seal you pick from a set of emoji. From Edit you can change your password, go private, or delete your account (asks for your password; removes every photo, note and place on the map). **Leaderboards** (overall, or one region at a time) rank public profiles by XP, species or rarest find. Profiles are public by default; private profiles never appear.

## How it is built

| Part | What it is |
|---|---|
| Identification | BioCLIP 2 scores the photo against every species on our list; that score is combined with how often each species is reported in that ecoregion that month (the location boost). `data_engine/identify.py`, behind the agreed contract in `contract/`. |
| Species list, rarity, month table | 1,356 Texas vertebrates built from GBIF sighting counts (`python -m data_engine.fetch_gbif_counts`, then `python -m data_engine.build_tables`). These files live in `data/` and are not in git (licensed data). Sources, filters and limitations: `docs/data-sources-log.md`. |
| Regions and map | EPA Level III ecoregions and the U.S. Census Texas outline (`python -m data_engine.fetch_ecoregions`). |
| Web app | Flask (`app/server.py`) with a plain HTML/CSS/JavaScript front end (`app/static/`). |
| Accounts and storage | Supabase: Auth for accounts, Postgres with row-level security for profiles and catches, and a private bucket for photos (`app/supabase_store.py`, tables in `app/supabase/schema.sql`). Every query is made with the logged-in person's own token, so the database itself only returns their rows. Without Supabase keys the app falls back to a local SQLite file (`app/store.py`), which the tests use. |
| Privacy | Protected species' locations are blurred to about 25 km **before** they are saved (`app/privacy.py`); the exact point is never written to the database. |
| Hosting | Google Cloud Run (`app/deploy/`). The image has BioCLIP 2 and the species embeddings built in, runs as one process, and sleeps when nobody is using it. |

## Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt  # Windows ARM: see the note in requirements.txt first
python -m data_engine.fetch_ecoregions   # once: downloads the map shapes into data/
python -m app                    # demo mode: instant, but guesses are random
python -m app --bioclip          # real BioCLIP 2 identification
python -m pytest
```

Open http://localhost:5000 and sign up with a **made-up** username and password.

- **Species tables:** without Person A's GBIF tables in `data/processed/`, the app uses the 84-species demo set in `app/demo_data/`.
- **Supabase (optional):** copy `.env.example` to `.env` and fill in the keys. Set up the project once by running `app/supabase/schema.sql` in the Supabase SQL Editor, then `python -m app.supabase.seed`. A project set up before a feature was added also needs the matching files in `app/supabase/migrations/`, run in number order. In the Supabase dashboard, turn off "Confirm email".
- **Demo accounts:** `python -m app.demo_data.seed_accounts` adds 5 made-up `demo_` accounts with catches, so the map shows other people's pins. It uses the local file unless you add `--supabase`, which puts the pins on everyone's map. All demo accounts use the password `demo-password-not-real`.
- **Deploy:** `python -m app.deploy.cloud_run` replaces the live site. `python -m app.deploy.cloud_run --preview` puts the checked-out code on a second link (`texdex-preview`) so the old and new versions can be compared side by side; both use the same Supabase project, so run any new migrations first (needs the Google Cloud CLI, logged in to the project).

## Known limitations

- Rarity follows what people report and where they go (over 95% of GBIF records are birds). Details are in `docs/data-sources-log.md`.
- Identification runs on a CPU, so with many people photographing at once each ID takes a few seconds.
- Free Supabase projects pause after 7 days with no activity; restore the project from the Supabase dashboard (no data is lost).

## Layout
```
contract/     shared ID function contract + fake (both agree before changing)
data_engine/  Person A: GBIF counts, regions, rarity, month table, BioCLIP scoring, real identify()
app/          Person B: server, catch flow, Dex, profile, privacy, storage, front end
  server.py          web routes (Flask)
  catch.py           photo -> check -> identify -> confirm -> save
  photo_check.py     blurry / dark / too small checks and the plain-language messages
  dex.py             species, regions, rarity lookups, collection computed from catches
  game.py            XP, levels, badges (all computed from catches)
  privacy.py         location blurring for protected species
  supabase_store.py  accounts, catches and photos in Supabase
  store.py           the same functions on a local SQLite file (tests, offline)
  supabase/          database schema with row-level security, and the seed script
  deploy/            Google Cloud Run: Dockerfile and deploy script
  static/            the one-page front end (HTML, CSS, JavaScript)
mocks/        fake sample data in the agreed formats
docs/         interface spec, per-person briefs, data-sources log
tests/        contract tests + each half's tests
data/         raw/licensed data, the local database and saved photos (git-ignored)
```
