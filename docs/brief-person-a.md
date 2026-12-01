# Brief: Person A (Data + AI)

Read `CLAUDE.md` and `docs/interface.md` first.

## You own
`data_engine/`, plus tests and docs for this half.

## Don't touch
`app/`, `contract/`, `docs/interface.md` (ask first if the contract seems wrong).

## Tasks (as built)

**Setup**
- [x] Download the EPA Level III ecoregions and the Texas outline
- [x] Agree on the handoff formats and the ID function contract with B

**Foundations**
- [x] Texas vertebrate sighting counts from the GBIF API, per ecoregion per month
- [x] Build the species list (1,356 species) from those counts
- [x] Rarity tiers (simple method) and the month-by-region table
- [x] **Hand off to B:** species list CSV + rarity table CSV in the exact format in `docs/interface.md`

**Core loop**
- [x] Real `identify()` in `data_engine/identify.py` with the location boost. It passes `tests/test_contract.py`.

**Polish**
- [x] Venomous-species warnings and simple species pages (name, family, rarity, photo)
- [x] Tests for region assignment, rarity math, and score combining
- [x] `docs/data-sources-log.md` (licenses, GBIF citation) and a limitations section

## Done means
- The species and rarity CSVs match `docs/interface.md` exactly
- `identify()` returns the contract format and passes the contract test
- All tests pass, and every data source is logged
