"""Safety warnings for animals that are dangerous without being venomous.

Venomous species already have their own warning, driven by the "venomous"
column in Person A's species list (docs/interface.md). Adding a "dangerous"
column there would change the shared contract, so instead this list lives
here in the app: it matches on the scientific family (or, where a family
mixes harmless and dangerous animals, on the exact species). It only
decides what warning to show; nothing about identification changes.

Why these: the animals in Texas that do hurt people (alligators, black
bears, mountain lions, feral hogs, javelinas, snapping turtles, sharks), and
the common rabies carriers (bats, skunks, raccoons, foxes and coyotes), where
the danger is a bite or scratch from an animal that may look harmless.
The steps follow Texas Parks and Wildlife and CDC guidance, kept general.
"""
from __future__ import annotations

# kind -> what the app shows. "label" is the small flag; "say" is the
# one-line warning; "steps" fold out underneath.
WARNINGS = {
    "alligator": {
        "label": "Dangerous",
        "say": "Alligators can move fast on land and in water. Stay at least 30 feet away.",
        "steps": [
            "Never feed or tease one. Feeding alligators is illegal in Texas.",
            "Keep children and pets away from the water's edge where alligators live.",
            "If it hisses or opens its mouth, back away slowly.",
            "If one grabs you, fight back hard and aim for its eyes and snout. Call 911.",
        ],
    },
    "bear": {
        "label": "Dangerous",
        "say": "Black bears avoid people, but don't approach one, especially a mother with cubs.",
        "steps": [
            "Don't run. Stay calm, speak firmly, and back away slowly.",
            "Make yourself look big. Keep children close.",
            "Never feed a bear or leave food out.",
            "If a black bear attacks, fight back with anything you have. Call 911.",
        ],
    },
    "big_cat": {
        "label": "Dangerous",
        "say": "Mountain lions rarely attack, but never approach one.",
        "steps": [
            "Don't run: running can trigger a chase.",
            "Face it, make yourself look big, and back away slowly. Pick up small children.",
            "If it comes closer, shout and throw things.",
            "If it attacks, fight back and stay on your feet. Call 911.",
        ],
    },
    "hog": {
        "label": "Can charge",
        "say": "Can charge if cornered, surprised, or protecting young.",
        "steps": [
            "Give it plenty of space and a clear way out. Never get between a mother and her young.",
            "Keep dogs on a leash.",
            "If it charges, get behind something solid or climb up out of reach.",
        ],
    },
    "snapping_turtle": {
        "label": "Strong bite",
        "say": "Snapping turtles bite hard and can reach a long way back over their own shell.",
        "steps": [
            "Never pick one up, even by the tail.",
            "Keep hands and feet well away from its head.",
            "To help one across a road, nudge it from behind with a long stick or shovel.",
        ],
    },
    "shark": {
        "label": "Dangerous",
        "say": "Bites are rare, but get out of the water calmly if a shark is close.",
        "steps": [
            "Avoid swimming at dawn and dusk, in murky water, or near people fishing.",
            "Stay in groups and close to shore.",
            "If someone is bitten, get them out of the water, press hard on the wound to stop the bleeding, and call 911.",
        ],
    },
    "rabies": {
        "label": "Rabies risk",
        "say": "Can carry rabies. Never touch one, especially if it acts strangely or is out in daytime.",
        "steps": [
            "Never pick up a bat, even a dead or grounded one.",
            "Keep pets away and make sure their rabies shots are up to date.",
            "If someone is bitten or scratched, wash the wound with soap and water for 15 minutes, then see a doctor today. Rabies shots work if they're given in time.",
            "Report the animal to local animal control.",
        ],
    },
}

# Exact species first (for mixed families), then whole families.
BY_SPECIES = {
    "Puma concolor": "big_cat",          # the cat family also has harmless bobcats and ocelots
}
BY_FAMILY = {
    "Alligatoridae": "alligator",
    "Crocodylidae": "alligator",         # same advice for any crocodilian
    "Ursidae": "bear",
    "Suidae": "hog",                     # feral hogs
    "Tayassuidae": "hog",                # javelinas (collared peccary)
    "Chelydridae": "snapping_turtle",
    "Carcharhinidae": "shark",           # bull, tiger, blacktip, ...
    "Sphyrnidae": "shark",               # hammerheads
    "Lamnidae": "shark",                 # mako, white
    # Rabies carriers: bats (every Texas bat family), skunks, raccoons, dogs/foxes/coyotes.
    "Vespertilionidae": "rabies", "Molossidae": "rabies", "Mormoopidae": "rabies",
    "Phyllostomidae": "rabies", "Natalidae": "rabies",
    "Mephitidae": "rabies", "Procyonidae": "rabies", "Canidae": "rabies",
}


def danger_for(scientific_name: str, family: str) -> dict | None:
    """The warning for a species, or None if it isn't on the list."""
    kind = BY_SPECIES.get(scientific_name) or BY_FAMILY.get(family)
    return {"kind": kind, **WARNINGS[kind]} if kind else None
