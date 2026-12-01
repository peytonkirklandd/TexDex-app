# Brief: Person B (App + Backend)

Read `CLAUDE.md` and `docs/interface.md` first.

## You own
`app/`, plus tests and docs for this half (README).

## Don't touch
`data_engine/`, `contract/`, `docs/interface.md` (ask first if the contract seems wrong). Never change model or ID logic; only call `identify()`.

## Build against mocks until A delivers
- Species/rarity data: `mocks/species_sample.csv`, `mocks/rarity_sample.csv`
- Identification: `from contract import identify` returns fake guesses while `USE_FAKE_ID=1` (the default)

## Tasks (as built)

**Setup**
- [x] GitHub repo (this starter), folder structure and `.gitignore`
- [x] Supabase project and a test sign-up from a script (`tests/test_supabase_store.py`, opt-in live test)
- [x] Agree on the handoff formats and the ID function contract with A

**Foundations**
- [x] Database tables (profiles, catches, species, rarity) with row-level security
- [x] Sign-up, log-in, and profile pages
- [x] App with every page; load species/rarity tables (mock first, then A's real CSVs)

**Core loop**
- [x] Catch flow: photo → ID → confirm → save
- [x] My Collection (the Dex: found species vs. blank outlines), computed from catches, not a separate table
- [x] Shared map, with protected species' locations blurred
- [x] Switch to A's real `identify()` (`USE_FAKE_ID=0`) and retest the catch flow

**Polish**
- [x] Duplicate-photo check
- [x] Deploy to Google Cloud Run (`app/deploy/`)
- [x] Tests for location blurring and collection logic
- [x] README

## Done means
- On a phone: sign up, catch an animal, and see it in My Collection and on the map
- Protected-species locations are blurred everywhere they appear
- All tests pass, and the app is deployed
