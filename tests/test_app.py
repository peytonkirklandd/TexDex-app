"""Tests for Person B's half: photo checks, location blurring, the Dex
(collection logic), the game rules, and the catch flow through the web API.

Everything runs on the made-up demo data and the fake ID function, with a
throwaway database in a temporary folder. No model, no network.
"""
import io
from datetime import date

import pytest
from PIL import Image, ImageFilter

from app import game, photo_check, store
from app.catch import CatchFlow
from app.config import DEMO, load_config
from app.dex import Dex
from app.privacy import BLUR_GRID_DEGREES, blur_location, location_to_store
from app.server import create_app
from contract.id_contract import Guess, IDResult

AUSTIN = (30.2672, -97.7431)


# ---------- helpers ----------

def sharp_image(size=(640, 480)) -> Image.Image:
    """Random speckle: lots of crisp detail, medium brightness. Random, so
    every call gives a different file (which the duplicate check needs)."""
    return Image.effect_noise(size, 70).convert("RGB")


def jpeg_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.delenv("TEXDEX_SPECIES_CSV", raising=False)
    cfg = load_config()
    cfg.update(db_path=tmp_path / "test.sqlite3", photo_dir=tmp_path / "photos",
               use_fake_id=True, warm_up_model=False,
               # Always the local SQLite file in tests, even if .env has Supabase keys.
               supabase_url=None, supabase_key=None,
               # No ecoregion file in tests: region lookups return '' (unknown).
               regions_geojson=tmp_path / "none.geojson", outline_geojson=tmp_path / "none2.geojson")
    return cfg


@pytest.fixture
def dex():
    return Dex(DEMO / "species.csv", DEMO / "rarity.csv", DEMO / "species_groups.csv")


@pytest.fixture
def client(config):
    return create_app(config).test_client()


def sign_up(client, username="ranger_test"):
    # Made-up test account (CLAUDE.md rule 5: never real credentials).
    return client.post("/api/signup", json={
        "username": username, "password": "not-a-real-password", "display_name": "Test Ranger"})


def send_photo(client, image=None, lat=AUSTIN[0], lon=AUSTIN[1]):
    data = {"photo": (io.BytesIO(jpeg_bytes(image or sharp_image())), "photo.jpg")}
    if lat is not None:
        data.update(lat=str(lat), lon=str(lon))
    return client.post("/api/identify", data=data, content_type="multipart/form-data")


def save_catch(flow, user, species_id, lat=None, lon=None) -> dict:
    """Save a catch straight through the catch flow, skipping the camera and
    the model: a pending ID where the "model" guessed species_id, then the
    user confirming it. Returns the reveal, like a real catch."""
    import secrets
    flow.photo_dir.mkdir(parents=True, exist_ok=True)
    photo = flow.photo_dir / f"{secrets.token_hex(6)}.jpg"
    sharp_image().save(photo)
    pending = store.add_pending(flow.db, user, str(photo), secrets.token_hex(6), lat, lon,
                                [{"species_id": species_id, "confidence": 0.9}])
    return flow.confirm_catch(user, pending, species_id)


# ---------- photo checks ----------

def test_sharp_photo_passes():
    assert photo_check.check_photo(sharp_image()) is None


def test_blurry_photo_is_rejected_in_plain_language():
    blurry = sharp_image().filter(ImageFilter.GaussianBlur(6))
    problem = photo_check.check_photo(blurry)
    assert problem["code"] == "blurry"
    # The message must say what is wrong and what to do, with no jargon.
    assert "blurry" in problem["title"].lower()
    assert problem["message"] and problem["tip"]


def test_blur_lowers_the_sharpness_score():
    image = sharp_image()
    assert photo_check.sharpness(image.filter(ImageFilter.GaussianBlur(6))) < photo_check.sharpness(image)


def test_dark_bright_and_tiny_photos_are_rejected():
    assert photo_check.check_photo(Image.new("RGB", (640, 480), (5, 5, 5)))["code"] == "too_dark"
    assert photo_check.check_photo(Image.new("RGB", (640, 480), (250, 250, 250)))["code"] == "too_bright"
    assert photo_check.check_photo(sharp_image((120, 90)))["code"] == "too_small"


# ---------- location blurring ----------

def test_blur_moves_the_point_but_not_far():
    lat, lon = blur_location(26.1234, -97.5678)
    assert (lat, lon) != (26.1234, -97.5678)
    assert abs(lat - 26.1234) <= BLUR_GRID_DEGREES / 2
    assert abs(lon - -97.5678) <= BLUR_GRID_DEGREES / 2


def test_nearby_points_blur_to_the_same_place():
    # Many sightings of one animal must not average out to its true spot.
    assert blur_location(26.01, -97.51) == blur_location(26.24, -97.74) == (26.125, -97.625)


def test_only_protected_species_are_blurred():
    assert location_to_store(False, 26.1234, -97.5678) == (26.1234, -97.5678)
    assert location_to_store(True, 26.1234, -97.5678) == blur_location(26.1234, -97.5678)
    assert location_to_store(True, None, None) == (None, None)


# ---------- the Dex (collection logic) ----------

def test_no_filters_shows_every_species_from_the_beginning(dex):
    view = dex.view([])
    assert len(view["entries"]) == view["total"] == 84
    assert [e["number"] for e in view["entries"]] == list(range(1, 85))
    assert view["caught"] == 0 and not any(e["caught"] for e in view["entries"])


def test_region_filter_only_shows_species_that_live_there(dex):
    gulf = dex.view([], region="outside_land")
    names = {e["common_name"] for e in gulf["entries"]}
    assert "Bull Shark" in names and "Red Drum" in names
    assert "Mule Deer" not in names


def test_group_filter_and_fish_are_included(dex):
    view = dex.view([])
    keys = [g["key"] for g in view["groups"]]
    assert keys == ["birds", "mammals", "reptiles", "amphibians", "fish", "sharks_rays"]
    sharks = dex.view([], group="sharks_rays")
    assert {e["animal_class"] for e in sharks["entries"]} == {"Elasmobranchii"}
    # Both filters together.
    hill_birds = dex.view([], region="30", group="birds")
    assert hill_birds["entries"] and all(e["group"] == "birds" for e in hill_birds["entries"])


def test_button_counts_match_what_tapping_them_shows(dex):
    view = dex.view([], region="outside_land")
    for group in view["groups"]:
        assert group["total"] == len(dex.view([], region="outside_land", group=group["key"])["entries"])


def test_unknown_class_gets_its_own_group_instead_of_being_dropped(tmp_path):
    (tmp_path / "s.csv").write_text(
        "species_id,scientific_name,common_name,family,protected,venomous\n"
        "x1,Limulus polyphemus,Atlantic Horseshoe Crab,Limulidae,no,no\n")
    (tmp_path / "g.csv").write_text("species_id,animal_class,icon\nx1,Merostomata,\n")
    (tmp_path / "r.csv").write_text("species_id,region,season,rarity_tier\nx1,34,summer,rare\n")
    view = Dex(tmp_path / "s.csv", tmp_path / "r.csv", tmp_path / "g.csv").view([])
    assert view["groups"][0]["label"] == "Merostomata"
    assert view["entries"][0]["icon"] == "🐾"


def test_collection_is_computed_from_catches(dex):
    catches = [
        {"id": 1, "species_id": "sp_0007", "caught_at": "2026-11-01T10:00:00", "region": "30", "tier": "common"},
        {"id": 2, "species_id": "sp_0007", "caught_at": "2026-11-05T10:00:00", "region": "30", "tier": "common"},
    ]
    view = dex.view(catches)
    deer = next(e for e in view["entries"] if e["species_id"] == "sp_0007")
    assert view["caught"] == 1
    assert deer["caught"] and deer["catch_count"] == 2
    assert deer["first_caught"] == "2026-11-01T10:00:00"
    assert deer["photo_id"] == 2  # the latest photo is the one shown


def test_near_you_this_season_only_lists_species_recorded_then(dex):
    # Whooping cranes winter on the coast (region 34) and are gone by summer.
    winter = {e["species_id"] for e in dex.view([], region="34", season="winter")["entries"]}
    summer = {e["species_id"] for e in dex.view([], region="34", season="summer")["entries"]}
    assert "sp_0005" in winter and "sp_0005" not in summer
    # Every species listed really has a record for that region and season.
    for sid in summer:
        assert "summer" in dex.rarity[(sid, "34")]


def test_near_you_lists_the_most_common_first(dex):
    view = dex.view([], region="30", season="spring")
    order = ["common", "uncommon", "rare", "very_rare"]
    ranks = [order.index(e["tier"]) for e in view["entries"]]
    assert ranks == sorted(ranks)
    assert view["season"] == "spring"


def test_season_needs_a_region_and_a_real_season_name(dex):
    # A season with no region, or a made-up season, is ignored rather than
    # silently emptying the Dex.
    assert len(dex.view([], season="winter")["entries"]) == 84
    assert dex.view([], region="30", season="monsoon")["season"] is None


def test_group_counts_match_the_near_you_list(dex):
    view = dex.view([], region="30", season="fall")
    for group in view["groups"]:
        shown = dex.view([], region="30", group=group["key"], season="fall")["entries"]
        assert group["total"] == len(shown)


def test_dex_api_understands_season_now(client):
    sign_up(client)
    data = client.get("/api/dex?region=30&season=now").get_json()
    assert data["season"] in {"spring", "summer", "fall", "winter"}
    assert data["entries"]


def test_tier_falls_back_from_season_to_region_to_statewide(dex):
    assert dex.tier("sp_0005", "34", "winter") == "very_rare"   # whooping crane
    assert dex.tier("sp_0005", "34", "summer") == "very_rare"   # not there in summer: region's tier
    assert dex.tier("sp_0005", "25") == "very_rare"             # not in that region: statewide
    assert dex.tier("no_such_species") == "uncommon"


# ---------- game rules ----------

def test_xp_rewards_rarity_and_new_species():
    assert game.xp_for_catch("very_rare", True) > game.xp_for_catch("rare", True) > game.xp_for_catch("common", True)
    assert game.xp_for_catch("common", False) < game.xp_for_catch("common", True)
    assert game.xp_for_catch("common", False) == 8  # 20% of 40


def test_levels_follow_the_square_rule():
    assert game.level_for_xp(0)["level"] == 1
    assert game.level_for_xp(99)["level"] == 1
    assert game.level_for_xp(100)["level"] == 2
    assert game.level_for_xp(400)["level"] == 3
    info = game.level_for_xp(150)
    assert (info["xp_into_level"], info["xp_for_level"], info["xp_to_next"]) == (50, 300, 250)
    assert game.level_for_xp(10 ** 9)["title"] == game.TITLES[-1]  # never runs off the list


def test_badges_come_from_catches(dex):
    none = {b["key"]: b["earned"] for b in game.badges([], dex)}
    assert not any(none.values())
    assert "group_fish" in none and "group_sharks_rays" in none  # built from the data

    shark = [{"id": 1, "species_id": "sp_0078", "region": "outside_land", "tier": "uncommon",
              "caught_at": "2026-07-01T10:00:00"}]
    earned = {b["key"] for b in game.badges(shark, dex) if b["earned"]}
    assert earned == {"first_catch", "group_sharks_rays", "gulf"}


# ---------- accounts ----------

def test_api_needs_a_login(client):
    assert client.get("/api/dex").status_code == 401
    assert client.get("/api/profile").status_code == 401
    assert send_photo(client).status_code == 401


def test_sign_up_log_in_and_log_out(client):
    assert sign_up(client).status_code == 200
    assert client.get("/api/profile").get_json()["user"]["display_name"] == "Test Ranger"
    assert sign_up(client).status_code == 409  # username taken
    client.post("/api/logout")
    assert client.get("/api/profile").status_code == 401
    wrong = client.post("/api/login", json={"username": "ranger_test", "password": "wrong-password"})
    assert wrong.status_code == 401
    right = client.post("/api/login", json={"username": "ranger_test", "password": "not-a-real-password"})
    assert right.status_code == 200


def test_weak_sign_ups_are_refused(client):
    assert client.post("/api/signup", json={"username": "ab", "password": "long-enough-pw"}).status_code == 400
    assert client.post("/api/signup", json={"username": "good_name", "password": "short"}).status_code == 400


def test_passwords_are_not_stored_in_plain_text(config):
    store.init_db(config["db_path"])
    store.create_user(config["db_path"], "someone", "not-a-real-password", "Someone")
    with store.connect(config["db_path"]) as conn:
        row = dict(conn.execute("SELECT * FROM users").fetchone())
    assert "not-a-real-password" not in str(row)


# ---------- the catch flow ----------

def test_photo_to_confirm_to_dex(client):
    sign_up(client)
    found = send_photo(client)
    assert found.status_code == 200
    body = found.get_json()
    assert body["ok"] and len(body["guesses"]) == 3
    pick = body["guesses"][0]

    reveal = client.post("/api/catches", json={
        "pending_id": body["pending_id"], "species_id": pick["species_id"]}).get_json()
    assert reveal["is_new_species"] and reveal["xp"] > 0
    assert any(b["key"] == "first_catch" for b in reveal["new_badges"])

    dex_view = client.get("/api/dex").get_json()
    entry = next(e for e in dex_view["entries"] if e["species_id"] == pick["species_id"])
    assert dex_view["caught"] == 1 and entry["caught"]
    assert client.get(f"/api/photos/{entry['photo_id']}").status_code == 200
    profile = client.get("/api/profile").get_json()
    assert profile["stats"]["catches"] == 1 and profile["level"]["xp"] == reveal["xp"]


def test_bad_photos_get_a_plain_language_error(client):
    sign_up(client)
    blurry = send_photo(client, sharp_image().filter(ImageFilter.GaussianBlur(6)))
    assert blurry.status_code == 422
    error = blurry.get_json()["error"]
    assert error["code"] == "blurry" and error["title"] and error["message"] and error["tip"]

    not_photo = client.post("/api/identify", data={"photo": (io.BytesIO(b"hello"), "x.jpg")},
                            content_type="multipart/form-data")
    assert not_photo.get_json()["error"]["code"] == "not_a_photo"


def test_can_only_confirm_a_species_the_model_guessed(client):
    sign_up(client)
    body = send_photo(client).get_json()
    guessed = {g["species_id"] for g in body["guesses"]}
    other = next(s for s in ("sp_0078", "sp_0079") if s not in guessed)
    refused = client.post("/api/catches", json={"pending_id": body["pending_id"], "species_id": other})
    assert refused.status_code == 400
    assert client.get("/api/dex").get_json()["caught"] == 0


def test_a_pending_id_works_only_once(client):
    sign_up(client)
    body = send_photo(client).get_json()
    payload = {"pending_id": body["pending_id"], "species_id": body["guesses"][0]["species_id"]}
    assert client.post("/api/catches", json=payload).status_code == 200
    assert client.post("/api/catches", json=payload).status_code == 400


def test_same_photo_twice_is_a_duplicate(client):
    sign_up(client)
    image = sharp_image()
    body = send_photo(client, image).get_json()
    client.post("/api/catches", json={"pending_id": body["pending_id"],
                                      "species_id": body["guesses"][0]["species_id"]})
    again = send_photo(client, image)
    assert again.status_code == 422 and again.get_json()["error"]["code"] == "duplicate"


def test_catch_works_without_a_location(client):
    sign_up(client)
    body = send_photo(client, lat=None).get_json()
    assert body["ok"] and body["region"] is None


def test_other_users_cannot_load_your_photo(config):
    app = create_app(config)
    alice, bob = app.test_client(), app.test_client()
    sign_up(alice, "alice_test")
    sign_up(bob, "bob_test")
    body = send_photo(alice).get_json()
    reveal = alice.post("/api/catches", json={
        "pending_id": body["pending_id"], "species_id": body["guesses"][0]["species_id"]}).get_json()
    assert alice.get(f"/api/photos/{reveal['catch_id']}").status_code == 200
    assert bob.get(f"/api/photos/{reveal['catch_id']}").status_code == 404
    assert bob.get("/api/dex").get_json()["caught"] == 0  # collections are per user


def test_protected_species_location_is_blurred_before_saving(config, dex):
    store.init_db(config["db_path"])
    user = store.create_user(config["db_path"], "ocelot_fan", "not-a-real-password", "Fan")
    flow = CatchFlow(config, dex)
    exact = (26.1234, -97.5678)
    ocelot = save_catch(flow, user, "sp_0006", *exact)   # protected
    deer = save_catch(flow, user, "sp_0007", *exact)     # not protected
    rows = {c["species_id"]: c for c in store.catches_for_user(config["db_path"], user)}

    assert ocelot["location_blurred"] and not deer["location_blurred"]
    assert (rows["sp_0006"]["latitude"], rows["sp_0006"]["longitude"]) == blur_location(*exact)
    assert (rows["sp_0007"]["latitude"], rows["sp_0007"]["longitude"]) == exact
    # The exact point is nowhere in the database for the protected catch.
    with store.connect(config["db_path"]) as conn:
        everything = str([tuple(r) for r in conn.execute("SELECT * FROM catches WHERE species_id='sp_0006'")])
        leftover = conn.execute("SELECT COUNT(*) FROM pending").fetchone()[0]
    assert "26.1234" not in everything and "97.5678" not in everything
    assert leftover == 0


def _fake_model(full_is_sure: bool, crop_is_sure: bool):
    """Stand-in for identify(): 'sure' or not depending on whether it is
    shown the whole photo or the cropped middle."""
    def identify(photo_path, latitude, longitude, obs_date):
        sure = crop_is_sure if str(photo_path).endswith("_crop.jpg") else full_is_sure
        top = 0.9 if sure else 0.2
        return IDResult(guesses=[Guess("sp_0007", top), Guess("sp_0001", 0.05), Guess("sp_0003", 0.01)],
                        not_sure=not sure)
    return identify


@pytest.mark.parametrize("crop_is_sure, expected", [(True, "too_far"), (False, "not_clear")])
def test_unsure_model_gives_the_right_reason(config, dex, monkeypatch, crop_is_sure, expected):
    config["use_fake_id"] = False  # behave as with the real model
    store.init_db(config["db_path"])
    user = store.create_user(config["db_path"], "far_away", "not-a-real-password", "Far")
    monkeypatch.setattr("app.catch.identify", _fake_model(False, crop_is_sure))

    result = CatchFlow(config, dex).start_identify(user, jpeg_bytes(sharp_image()), *AUSTIN)

    assert result["ok"] is False and result["error"]["code"] == expected
    # Nothing is kept from a rejected photo.
    assert not list((config["photo_dir"]).rglob("*.jpg"))


def test_sure_model_goes_through(config, dex, monkeypatch):
    config["use_fake_id"] = False
    store.init_db(config["db_path"])
    user = store.create_user(config["db_path"], "close_up", "not-a-real-password", "Close")
    monkeypatch.setattr("app.catch.identify", _fake_model(True, True))
    result = CatchFlow(config, dex).start_identify(user, jpeg_bytes(sharp_image()), *AUSTIN)
    assert result["ok"] and result["guesses"][0]["common_name"] == "White-tailed Deer"


def test_phone_low_match_warning_sits_above_the_server_cutoff():
    """The phone's "not a strong match, maybe retake" note (LOW_MATCH in
    app.js) only makes sense above NOT_SURE_CUTOFF: the server already
    rejects anything below that, so an equal or lower value means the note
    can never appear with the real model."""
    import re
    from pathlib import Path
    from contract.id_contract import NOT_SURE_CUTOFF
    js = (Path(__file__).parent.parent / "app" / "static" / "app.js").read_text(encoding="utf-8")
    low_match = float(re.search(r"const LOW_MATCH = ([0-9.]+);", js).group(1))
    assert NOT_SURE_CUTOFF < low_match < 1


# ---------- the map tab ----------

OUTLINE = ('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"NAME":"Texas"},'
           '"geometry":{"type":"Polygon","coordinates":[[[-107,25.5],[-93,25.5],[-93,36.6],[-107,36.6],[-107,25.5]]]}}]}')


@pytest.fixture
def map_config(config, tmp_path):
    """Config with made-up map shapes: the two fake region boxes from
    tests/fixtures and a plain rectangle standing in for the Texas outline."""
    from pathlib import Path
    outline = tmp_path / "outline.geojson"
    outline.write_text(OUTLINE)
    config.update(outline_geojson=outline,
                  regions_geojson=Path(__file__).parent / "fixtures" / "regions_sample.geojson")
    return config


def _catch(client, lat, lon):
    body = send_photo(client, lat=lat, lon=lon).get_json()
    return client.post("/api/catches", json={
        "pending_id": body["pending_id"], "species_id": body["guesses"][0]["species_id"]}).get_json()


def test_map_without_shape_files_says_unavailable(client):
    sign_up(client)
    assert client.get("/api/map").get_json() == {"available": False}


def test_each_located_catch_becomes_a_pin_in_its_region(map_config):
    app = create_app(map_config)
    alice, bob = app.test_client(), app.test_client()
    sign_up(alice, "alice_test")
    sign_up(bob, "bob_test")
    reveal = _catch(alice, *AUSTIN)          # inside fake region "30"
    send_photo(alice, lat=None)              # never confirmed, and no location: no pin

    mine = alice.get("/api/map").get_json()
    assert mine["available"] and len(mine["pins"]) == 1
    pin = mine["pins"][0]
    assert pin["region"] == "30" and pin["mine"] and pin["catch_id"] == reveal["catch_id"]
    assert pin["common_name"] == reveal["species"]["common_name"]
    # Every region comes with a rectangle to zoom to, and the pin is inside its region's.
    box = next(r["bbox"] for r in mine["regions"] if r["code"] == "30")
    assert box[0] <= pin["x"] <= box[2] and box[1] <= pin["y"] <= box[3]

    # Someone else sees the same pin, but not whose it is and not the photo.
    theirs = bob.get("/api/map").get_json()["pins"][0]
    assert theirs["mine"] is False and theirs["catch_id"] is None
    assert "user_id" not in theirs and "latitude" not in theirs


def test_protected_species_pin_is_only_a_rough_area(map_config, dex, tmp_path):
    from app.texas_map import build_map, project_point
    store.init_db(map_config["db_path"])
    user = store.create_user(map_config["db_path"], "ocelot_fan", "not-a-real-password", "Fan")
    photo = tmp_path / "ocelot.jpg"
    sharp_image().save(photo)
    exact = (29.6134, -98.4178)
    pending = store.add_pending(map_config["db_path"], user, str(photo), "hash", *exact,
                                [{"species_id": "sp_0006", "confidence": 0.9}])
    CatchFlow(map_config, dex).confirm_catch(user, pending, "sp_0006")

    client = create_app(map_config).test_client()
    client.post("/api/login", json={"username": "ocelot_fan", "password": "not-a-real-password"})
    pin = client.get("/api/map").get_json()["pins"][0]

    drawing = build_map(map_config["regions_geojson"], map_config["outline_geojson"])
    assert pin["approximate"] is True
    # The pin sits on the blurred point (rounded to about 1 km like every shared pin).
    from app.privacy import location_for_shared_map
    assert (pin["x"], pin["y"]) == project_point(drawing, *location_for_shared_map(*blur_location(*exact)))
    assert (pin["x"], pin["y"]) != project_point(drawing, *exact)


# ---------- species page: rarity explanation and venom first aid ----------

def test_species_page_shows_its_xp_and_any_bounty_bonus(client, dex):
    """Full new-species XP before you have it, the repeat share after; the
    bounty bonus only while this month's bounty is unclaimed."""
    from app import bounty
    sign_up(client)
    today = date.today()
    sid, tier, bonus = bounty.bounties_for(dex, today.year, today.month)[0]
    detail = client.get(f"/api/species/{sid}").get_json()
    assert detail["xp"] == game.xp_for_catch(detail["tier"], is_new_species=True)
    assert detail["bonus_xp"] == bonus > 0
    # The Dex card face carries the bonus (and nothing for other species).
    entries = {e["species_id"]: e for e in client.get("/api/dex").get_json()["entries"]}
    assert entries[sid]["bonus_xp"] == bonus
    assert sum(1 for e in entries.values() if e["bonus_xp"]) <= 3


def test_species_xp_drops_to_the_repeat_share_once_caught(client):
    sign_up(client)
    reveal = catch_one(client)
    sid = reveal["species"]["species_id"]
    detail = client.get(f"/api/species/{sid}").get_json()
    assert detail["xp"] == game.xp_for_catch(detail["tier"], is_new_species=False)


def test_venom_first_aid_is_shown_wherever_the_warning_is():
    """Every venomous warning in the front end is the one shared VENOM_HTML,
    and it carries the emergency numbers as tap-to-call links."""
    from pathlib import Path
    js = (Path(__file__).parent.parent / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'href="tel:911"' in js and 'href="tel:18002221222"' in js
    # One function picks the warning; the guess sheet, the new entry and the
    # species page all use it.
    assert "if (sp.venomous) return VENOM_HTML;" in js
    assert js.count("safetyHtml(chosen)") == 1 and js.count("${safetyHtml(sp)}") == 2
    assert "Venomous. Admire" not in js and "pick up this animal" not in js  # old one-off texts gone


# ---------- demo accounts seed script ----------

def test_seed_script_makes_demo_accounts_with_pins(map_config, dex):
    from app.demo_data import seed_accounts
    from app.privacy import location_to_store

    result = seed_accounts.seed(map_config, use_supabase=False, catches_each=4)
    assert len(result["created"]) == len(seed_accounts.ACCOUNTS) and not result["skipped"]

    # Each demo account can log in and has its catches.
    db = map_config["db_path"]
    for username, _name, _home in seed_accounts.ACCOUNTS:
        user_id = store.check_login(db, username, seed_accounts.PASSWORD)
        assert user_id is not None and len(store.catches_for_user(db, user_id)) == 4

    # A real user sees them on the shared map as other people's pins.
    client = create_app(map_config).test_client()
    sign_up(client)
    pins = client.get("/api/map").get_json()["pins"]
    assert pins and all(p["mine"] is False and p["catch_id"] is None for p in pins)

    # Protected species went through the same blurring as a real catch:
    # every stored point is already on the 25 km grid. (The seed is fixed,
    # so this run always includes protected species; the count check makes
    # sure the loop is never silently checking nothing.)
    protected = [p for p in store.all_catch_points(db) if dex.species[p["species_id"]]["protected"]]
    assert protected
    for point in protected:
        assert (point["latitude"], point["longitude"]) == location_to_store(
            True, point["latitude"], point["longitude"])

    # Running it again changes nothing.
    again = seed_accounts.seed(map_config, use_supabase=False, catches_each=4)
    assert not again["created"] and len(again["skipped"]) == len(seed_accounts.ACCOUNTS)


def test_seed_script_will_not_touch_supabase_without_keys(config):
    from app.demo_data import seed_accounts
    config.update(supabase_url=None, supabase_key=None)
    with pytest.raises(SystemExit):
        seed_accounts.seed(config, use_supabase=True)


# ---------- uploaded photos: camera-notes (EXIF) check ----------

def camera_jpeg(taken=None, camera=("Apple", "iPhone 15"), gps=(30.2672, -97.7431)) -> bytes:
    """A noise photo carrying the EXIF a phone writes. taken=None means now."""
    from datetime import datetime
    from PIL import TiffImagePlugin
    exif = Image.Exif()
    if camera:
        exif[271], exif[272] = camera
    exif.get_ifd(0x8769)[36867] = (taken or datetime.now()).strftime("%Y:%m:%d %H:%M:%S")
    if gps:
        def dms(value):
            value = abs(value)
            d = int(value); m = int((value - d) * 60); s = (value - d - m / 60) * 3600
            return tuple(TiffImagePlugin.IFDRational(x) for x in (d, m, round(s, 4)))
        lat, lon = gps
        exif.get_ifd(0x8825).update({1: "N" if lat >= 0 else "S", 2: dms(lat),
                                     3: "E" if lon >= 0 else "W", 4: dms(lon)})
    buffer = io.BytesIO()
    sharp_image().save(buffer, "JPEG", quality=92, exif=exif)
    return buffer.getvalue()


def upload(client, photo: bytes):
    return client.post("/api/identify", content_type="multipart/form-data",
                       data={"photo": (io.BytesIO(photo), "IMG_0001.jpg"), "source": "upload"})


def test_camera_notes_are_read_from_an_upload():
    meta = photo_check.read_upload_metadata(Image.open(io.BytesIO(camera_jpeg())))
    assert meta["camera"] == "Apple iPhone 15" and meta["taken"] is not None
    assert meta["latitude"] == pytest.approx(30.2672, abs=1e-4)
    assert meta["longitude"] == pytest.approx(-97.7431, abs=1e-4)


def test_upload_from_a_camera_this_week_is_accepted(client):
    sign_up(client)
    response = upload(client, camera_jpeg())
    assert response.status_code == 200 and response.get_json()["ok"]


def test_web_image_without_camera_notes_is_refused(client):
    sign_up(client)
    # A plain JPEG with no EXIF: what a picture saved from Google Images looks like.
    response = upload(client, jpeg_bytes(sharp_image()))
    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "not_from_camera"
    # A date but no camera name is refused too.
    assert upload(client, camera_jpeg(camera=None)).get_json()["error"]["code"] == "not_from_camera"


def test_old_upload_is_refused(client):
    from datetime import datetime, timedelta
    sign_up(client)
    old = datetime.now() - timedelta(days=photo_check.UPLOAD_MAX_AGE_DAYS + 3)
    assert upload(client, camera_jpeg(taken=old)).get_json()["error"]["code"] == "too_old"
    future = datetime.now() + timedelta(days=5)
    assert upload(client, camera_jpeg(taken=future)).get_json()["error"]["code"] == "too_old"


def test_upload_location_comes_from_the_photo_not_the_phone(config, dex, monkeypatch):
    store.init_db(config["db_path"])
    user = store.create_user(config["db_path"], "uploader", "not-a-real-password", "Up")
    flow = CatchFlow(config, dex)
    # The phone says El Paso, the photo says Austin: the photo wins.
    flow.start_identify(user, camera_jpeg(gps=AUSTIN), 31.76, -106.48, source="upload")
    with store.connect(config["db_path"]) as conn:
        row = conn.execute("SELECT latitude, longitude FROM pending").fetchone()
    assert row["latitude"] == pytest.approx(AUSTIN[0], abs=1e-4)
    # No GPS in the file: no location at all, rather than the phone's.
    flow.start_identify(user, camera_jpeg(gps=None), 31.76, -106.48, source="upload")
    with store.connect(config["db_path"]) as conn:
        row = conn.execute("SELECT latitude, longitude FROM pending").fetchone()
    assert row["latitude"] is None and row["longitude"] is None


def test_live_camera_photos_need_no_camera_notes(client):
    # The canvas copy our page sends has no EXIF; that must still work.
    sign_up(client)
    assert send_photo(client).get_json()["ok"]


# ---------- personal notes ----------

def catch_one(client) -> dict:
    """Take a photo and save the top guess. Returns the reveal."""
    body = send_photo(client).get_json()
    return client.post("/api/catches", json={
        "pending_id": body["pending_id"], "species_id": body["guesses"][0]["species_id"]}).get_json()


def test_owner_can_write_a_note_and_read_it_back(client):
    sign_up(client)
    reveal = catch_one(client)
    saved = client.put(f"/api/catches/{reveal['catch_id']}/notes", json={"notes": "  Basking on a rock.  "})
    assert saved.status_code == 200 and saved.get_json()["notes"] == "Basking on a rock."
    detail = client.get(f"/api/species/{reveal['species']['species_id']}").get_json()
    assert detail["catches"][0]["notes"] == "Basking on a rock."


def test_nobody_else_can_write_your_notes(config):
    owner, other = create_app(config).test_client(), create_app(config).test_client()
    sign_up(owner, "note_owner")
    sign_up(other, "note_snoop")
    reveal = catch_one(owner)
    response = other.put(f"/api/catches/{reveal['catch_id']}/notes", json={"notes": "mine now"})
    assert response.status_code == 404
    detail = owner.get(f"/api/species/{reveal['species']['species_id']}").get_json()
    assert detail["catches"][0]["notes"] == ""


def test_notes_have_a_length_limit(client):
    from app.server import NOTES_MAX
    sign_up(client)
    reveal = catch_one(client)
    too_long = client.put(f"/api/catches/{reveal['catch_id']}/notes", json={"notes": "x" * (NOTES_MAX + 1)})
    assert too_long.status_code == 400


def test_notes_never_reach_the_shared_map(map_config):
    owner, other = create_app(map_config).test_client(), create_app(map_config).test_client()
    sign_up(owner, "private_pat")
    sign_up(other, "map_viewer")
    reveal = catch_one(owner)
    owner.put(f"/api/catches/{reveal['catch_id']}/notes", json={"notes": "my secret spot"})
    for client in (owner, other):
        assert "my secret spot" not in client.get("/api/map").get_data(as_text=True)


def test_old_database_gets_the_notes_column(tmp_path):
    import sqlite3
    db = tmp_path / "old.sqlite3"
    # The catches table exactly as it was before notes existed.
    old_schema = store.SCHEMA.replace(",\n    notes      TEXT NOT NULL DEFAULT ''", "")
    assert "notes" not in old_schema
    with sqlite3.connect(db) as conn:
        conn.executescript(old_schema)
    store.init_db(db)
    with store.connect(db) as conn:
        assert "notes" in {r["name"] for r in conn.execute("PRAGMA table_info(catches)")}


# ---------- first logged in [region] by @user ----------

def test_first_catch_in_a_region_is_credited_to_that_user(config, dex):
    db = config["db_path"]
    store.init_db(db)
    flow = CatchFlow(config, dex)
    first = store.create_user(db, "early_bird", "not-a-real-password", "Early")
    second = store.create_user(db, "late_comer", "not-a-real-password", "Late")
    flow.region_at = lambda lat, lon: "30" if lat is not None else ""  # skip the shape file

    assert save_catch(flow, first, "sp_0001", *AUSTIN)["first_in_region"] is True
    assert save_catch(flow, second, "sp_0001", *AUSTIN)["first_in_region"] is False  # already taken
    assert save_catch(flow, first, "sp_0001")["first_in_region"] is False  # no location, no region
    firsts = store.first_logged(db, "sp_0001")
    assert [(f["region"], f["username"]) for f in firsts] == [("30", "early_bird")]


def test_species_page_lists_first_logged_without_locations(map_config):
    owner, other = create_app(map_config).test_client(), create_app(map_config).test_client()
    sign_up(owner, "pioneer")
    sign_up(other, "follower")
    reveal = catch_one(owner)
    assert reveal["first_in_region"] is True
    sid = reveal["species"]["species_id"]

    mine = owner.get(f"/api/species/{sid}").get_json()["first_logged"]
    theirs = other.get(f"/api/species/{sid}").get_json()["first_logged"]
    assert mine[0]["you"] is True and theirs[0]["you"] is False
    assert theirs[0]["username"] == "pioneer" and theirs[0]["region"]["code"] == "30"
    # Only region, name and date: never where exactly, or the photo.
    assert set(theirs[0]) == {"region", "username", "date", "you"}


# ---------- region-coloured card frames ----------

def test_caught_card_is_framed_in_its_first_region(dex):
    from app.dex import region_info
    catches = [
        {"id": 1, "species_id": "sp_0001", "caught_at": "2026-11-01", "region": ""},    # no location
        {"id": 2, "species_id": "sp_0001", "caught_at": "2026-11-02", "region": "30"},  # first WITH a region
        {"id": 3, "species_id": "sp_0001", "caught_at": "2026-11-03", "region": "24"},
    ]
    entries = {e["species_id"]: e for e in dex.view(catches)["entries"]}
    assert entries["sp_0001"]["first_region"] == region_info("30")
    assert entries["sp_0002"]["first_region"] is None  # not caught: no frame
    only_unlocated = dex.view(catches[:1])["entries"]
    assert next(e for e in only_unlocated if e["species_id"] == "sp_0001")["first_region"] is None


# ---------- comparing two species ----------

def test_compare_lines_up_both_species_by_region(dex):
    result = dex.compare("sp_0001", "sp_0002")
    a_regions = {r["code"] for r in dex.detail("sp_0001")["regions"]}
    b_regions = {r["code"] for r in dex.detail("sp_0002")["regions"]}
    # One row for every region where EITHER lives, none twice.
    assert [r["code"] for r in result["regions"]] == [c for c in dex.regions if c in a_regions | b_regions]
    assert result["shared_regions"] == len(a_regions & b_regions)
    for row in result["regions"]:
        if row["code"] not in b_regions:
            assert all(t is None for t in row["b"].values())  # blank, not missing
    assert "regions" not in result["a"]  # replaced by the combined rows
    assert dex.compare("sp_0001", "no_such_species") is None


def test_compare_api_counts_your_own_photos(client):
    sign_up(client)
    reveal = catch_one(client)
    sid = reveal["species"]["species_id"]
    other = "sp_0002" if sid != "sp_0002" else "sp_0003"
    result = client.get(f"/api/compare?a={sid}&b={other}").get_json()
    assert result["a"]["catch_count"] == 1 and result["b"]["catch_count"] == 0
    assert client.get("/api/compare?a=sp_0001&b=nope").status_code == 404


# ---------- monthly bounties ----------

def test_bounties_are_stable_safe_and_in_season(dex):
    from app import bounty
    from data_engine.rarity import SEASON_BY_MONTH
    for month in range(1, 13):
        picks = bounty.bounties_for(dex, 2026, month)
        assert picks == bounty.bounties_for(dex, 2026, month)  # same month, same picks
        assert len(picks) == 3 and len({sid for sid, _t, _x in picks}) == 3
        in_season = bounty.season_tiers(dex, SEASON_BY_MONTH[month])
        for sid, tier, bonus in picks:
            sp = dex.species[sid]
            assert not sp["protected"] and not sp["venomous"]   # never sends anyone after these
            assert in_season[sid] == tier and bonus == game.XP_NEW_SPECIES[tier]
    # The demo data has all three tiers in every season, so one of each.
    assert [t for _s, t, _x in bounty.bounties_for(dex, 2026, 12)] == ["common", "uncommon", "rare"]
    # Different months generally differ (not a fixed list).
    assert len({bounty.bounties_for(dex, 2026, m) for m in range(1, 13)}) > 1


def test_bounty_bonus_is_paid_once_per_month(dex):
    from datetime import date
    from app import bounty
    today = date(2026, 12, 15)
    sid, _tier, bonus = bounty.bounties_for(dex, 2026, 12)[0]
    assert bounty.bonus_xp(dex, sid, [], today) == bonus
    # Already caught it this month: no second bonus.
    this_month = [{"species_id": sid, "caught_at": "2026-12-02T09:00:00+00:00"}]
    assert bounty.bonus_xp(dex, sid, this_month, today) == 0
    # Caught it last month: this month's bonus is still there.
    last_month = [{"species_id": sid, "caught_at": "2026-11-28T09:00:00+00:00"}]
    assert bounty.bonus_xp(dex, sid, last_month, today) == bonus
    # Not a bounty: nothing extra.
    others = {s for s, _t, _x in bounty.bounties_for(dex, 2026, 12)}
    not_bounty = next(s for s in dex.species if s not in others)
    assert bounty.bonus_xp(dex, not_bounty, [], today) == 0


def test_catching_a_bounty_adds_the_bonus_to_saved_xp(config, dex):
    from datetime import date
    from app import bounty
    db = config["db_path"]
    store.init_db(db)
    user = store.create_user(db, "bounty_hunter", "not-a-real-password", "Hunter")
    today = date.today()
    sid, _tier, bonus = bounty.bounties_for(dex, today.year, today.month)[0]
    flow = CatchFlow(config, dex)

    first = save_catch(flow, user, sid)
    assert first["bounty_xp"] == bonus
    assert first["xp"] == game.xp_for_catch(first["species"]["tier"], True) + bonus
    assert store.catches_for_user(db, user)[0]["xp"] == first["xp"]  # the bonus is saved
    assert save_catch(flow, user, sid)["bounty_xp"] == 0  # same species, same month


def test_bounties_api_shows_claimed(client):
    sign_up(client)
    data = client.get("/api/bounties").get_json()
    assert len(data["bounties"]) == 3 and not any(b["claimed"] for b in data["bounties"])
    assert all({"species_id", "common_name", "tier", "bonus_xp"} <= set(b) for b in data["bounties"])


# ---------- public profiles and leaderboards ----------

def test_profiles_start_public_and_can_go_private(client):
    sign_up(client)
    assert client.get("/api/profile").get_json()["user"]["is_public"] is True
    went_private = client.post("/api/profile", json={"is_public": False}).get_json()
    assert went_private["user"]["is_public"] is False
    # Editing the name alone leaves the setting alone.
    assert client.post("/api/profile", json={"display_name": "New Name"}).get_json()["user"]["is_public"] is False
    # Only a real true makes a profile public.
    assert client.post("/api/profile", json={"is_public": "yes"}).get_json()["user"]["is_public"] is False
    assert client.post("/api/profile", json={"is_public": True}).get_json()["user"]["is_public"] is True


def test_existing_accounts_are_made_public_once(config):
    """An old database (private by default) is switched to public once; a
    user who goes private afterwards stays private across restarts."""
    import sqlite3
    db = config["db_path"]
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as conn:  # the old table, before public-by-default
        conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, "
                     "display_name TEXT NOT NULL, avatar TEXT NOT NULL DEFAULT 'x', password_hash TEXT NOT NULL, "
                     "salt TEXT NOT NULL, created_at TEXT NOT NULL, is_public INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO users (username, display_name, password_hash, salt, created_at) "
                     "VALUES ('old_timer', 'Old', 'h', '00', '2026-01-01')")
    store.init_db(db)
    assert store.get_user(db, 1)["is_public"] is True
    store.update_profile(db, 1, "Old", "x", False)
    store.init_db(db)  # e.g. the server restarting
    assert store.get_user(db, 1)["is_public"] is False


def board_rows():
    """Made-up leaderboard rows (what store.public_catches returns)."""
    def row(user, species, region, tier, xp):
        return {"username": user, "display_name": user.title(), "avatar": "🤠",
                "species_id": species, "region": region, "tier": tier, "xp": xp}
    return [
        row("ann", "sp_0001", "30", "common", 40), row("ann", "sp_0007", "30", "common", 40),
        row("ann", "sp_0003", "24", "common", 40),
        row("bo", "sp_0006", "24", "very_rare", 600),
        row("cy", "sp_0001", "30", "common", 40), row("cy", "sp_0002", "30", "uncommon", 100),
        row("cy", "sp_0004", "30", "rare", 250), row("cy", "sp_0005", "", "common", 40),
    ]


def test_leaderboard_overall_rankings(dex):
    from app import leaderboard

    def names(board):
        return [e["username"] for e in board["entries"]]
    assert names(leaderboard.build(board_rows(), dex, sort="xp")) == ["bo", "cy", "ann"]       # 600, 430, 120
    assert names(leaderboard.build(board_rows(), dex, sort="species")) == ["cy", "ann", "bo"]  # 4, 3, 1
    rarest = leaderboard.build(board_rows(), dex, sort="rarest")
    assert names(rarest) == ["bo", "cy", "ann"]
    assert rarest["entries"][0]["rarest"]["tier"] == "very_rare"
    assert leaderboard.build(board_rows(), dex, sort="nonsense")["entries"][0]["username"] == "bo"  # falls back to xp


def test_region_leaderboard_counts_only_that_region(dex):
    from app import leaderboard
    board = leaderboard.build(board_rows(), dex, region="30", sort="xp", me="ann")
    # bo has nothing in region 30; cy's catch with no region doesn't count.
    assert [(e["username"], e["xp"], e["species"]) for e in board["entries"]] == [("cy", 390, 3), ("ann", 80, 2)]
    assert board["mine"]["username"] == "ann" and board["mine"]["you"] is True


def test_private_profiles_never_reach_the_leaderboard(config):
    public, private = create_app(config).test_client(), create_app(config).test_client()
    sign_up(public, "show_me")
    sign_up(private, "hide_me")
    private.post("/api/profile", json={"is_public": False})
    catch_one(public)
    catch_one(private)
    for client in (public, private):
        body = client.get("/api/leaderboard").get_data(as_text=True)
        assert "show_me" in body and "hide_me" not in body
    board = private.get("/api/leaderboard").get_json()
    assert board["you_are_public"] is False and board["mine"] is None
    assert store.public_catches(config["db_path"])[0].keys() == {
        "username", "display_name", "avatar", "species_id", "region", "tier", "xp"}


def test_region_leaderboard_api(map_config):
    client = create_app(map_config).test_client()
    sign_up(client, "region_ace")
    client.post("/api/profile", json={"is_public": True})
    catch_one(client)  # Austin: region 30 in the test shapes
    in_30 = client.get("/api/leaderboard?region=30&sort=species").get_json()
    assert in_30["region"]["code"] == "30" and in_30["sort"] == "species"
    assert in_30["entries"][0]["username"] == "region_ace"
    assert client.get("/api/leaderboard?region=24").get_json()["entries"] == []



# ---------- danger warnings (not venom) ----------

def test_dangerous_animals_get_a_warning_and_harmless_ones_dont(dex):
    from app.danger import WARNINGS, danger_for
    by_name = {sp["common_name"]: sp for sp in dex.species.values()}
    assert by_name["American Alligator"]["danger"]["kind"] == "alligator"
    assert by_name["Mountain Lion"]["danger"]["kind"] == "big_cat"
    assert by_name["Feral Hog"]["danger"]["kind"] == "hog"
    assert by_name["Bull Shark"]["danger"]["kind"] == "shark"
    assert by_name["Mexican Free-tailed Bat"]["danger"]["kind"] == "rabies"
    # Same cat family as the mountain lion, but not on the list.
    assert danger_for("Lynx rufus", "Felidae") is None
    assert by_name["White-tailed Deer"]["danger"] is None
    # Venomous animals keep only their venom warning.
    assert all(sp["danger"] is None for sp in dex.species.values() if sp["venomous"])
    # Every kind of warning has its words and steps.
    assert all(w["label"] and w["say"] and w["steps"] for w in WARNINGS.values())


def test_species_page_sends_the_danger_warning(client):
    sign_up(client)
    alligator = next(sid for sid, sp in Dex(DEMO / "species.csv", DEMO / "rarity.csv",
                                           DEMO / "species_groups.csv").species.items()
                     if sp["common_name"] == "American Alligator")
    assert client.get(f"/api/species/{alligator}").get_json()["danger"]["label"] == "Dangerous"


# ---------- species text, related species ----------

def test_every_demo_species_has_our_description_fun_fact_and_credit(dex):
    for sp in dex.species.values():
        assert sp["description"] and sp["fun_fact"], sp["common_name"]
        assert sp["source"]["url"].startswith("https://en.wikipedia.org/wiki/")
        assert len(sp["description"]) <= 220 and len(sp["fun_fact"]) <= 170  # short, as designed


def test_species_text_is_left_out_of_the_dex_list_but_on_the_species_page(client):
    sign_up(client)
    entry = client.get("/api/dex").get_json()["entries"][0]
    assert "description" not in entry and "fun_fact" not in entry
    detail = client.get(f"/api/species/{entry['species_id']}").get_json()
    assert detail["description"] and detail["fun_fact"] and detail["source"]["title"]


def test_related_species_same_genus_first_then_family(dex):
    by_name = {sp["common_name"]: sp["species_id"] for sp in dex.species.values()}
    related = dex.related(by_name["Northern Cottonmouth"])
    assert [r["why"] for r in related][:1] == ["Same genus"]
    assert related[0]["common_name"] == "Broad-banded Copperhead"  # also Agkistrodon
    assert all(r["why"] == "Same family" for r in related[1:])
    assert by_name["Northern Cottonmouth"] not in {r["species_id"] for r in related}
    assert len(dex.related(by_name["White-tailed Deer"])) <= 4


def test_species_without_text_just_shows_none(tmp_path):
    (tmp_path / "s.csv").write_text("species_id,scientific_name,common_name,family,protected,venomous\n"
                                    "x1,Aus bus,Test Animal,Testidae,no,no\n")
    (tmp_path / "r.csv").write_text("species_id,region,season,rarity_tier\n")
    sp = Dex(tmp_path / "s.csv", tmp_path / "r.csv").species["x1"]
    assert sp["description"] == "" and sp["fun_fact"] == "" and sp["source"] is None


# ---------- streaks and seasonal badges ----------

def catches_on(*stamps, species="sp_0001"):
    return [{"species_id": species, "caught_at": s, "region": "", "tier": "common", "xp": 40} for s in stamps]


def test_streak_counts_days_in_a_row_in_texas_time():
    from datetime import date
    # 7 pm in Austin on Dec 3 is 1 am UTC on Dec 4: it must count as Dec 3.
    days = catches_on("2026-12-01T15:00:00+00:00", "2026-12-02T15:00:00+00:00",
                      "2026-12-04T01:00:00+00:00")
    assert game.texas_day(days[2]["caught_at"]) == date(2026, 12, 3)
    streak = game.streaks(days, today=date(2026, 12, 3))
    assert streak == {"current": 3, "best": 3, "today_done": True}
    # The next day the streak is still alive (you have today to log something)...
    assert game.streaks(days, today=date(2026, 12, 4))["current"] == 3
    # ...but after a whole empty day it's gone; the best is kept.
    assert game.streaks(days, today=date(2026, 12, 5)) == {"current": 0, "best": 3, "today_done": False}
    assert game.streaks([], today=date(2026, 12, 5)) == {"current": 0, "best": 0, "today_done": False}


def test_streak_badges_use_the_best_streak(dex):
    week = catches_on(*[f"2026-11-{d:02d}T18:00:00+00:00" for d in range(1, 8)])
    earned = {b["key"] for b in game.badges(week, dex) if b["earned"]}
    assert {"streak_3", "streak_7"} <= earned and "streak_30" not in earned


def test_seasonal_badges(dex):
    winter = [c for i, sid in enumerate(list(dex.species)[:10])
              for c in catches_on(f"2026-01-{i + 1:02d}T18:00:00+00:00", species=sid)]
    earned = {b["key"] for b in game.badges(winter, dex) if b["earned"]}
    assert "season_winter" in earned and "season_summer" not in earned and "all_seasons" not in earned
    every_season = catches_on("2026-01-05T18:00:00+00:00", "2026-04-05T18:00:00+00:00",
                              "2026-07-05T18:00:00+00:00", "2026-10-05T18:00:00+00:00")
    assert "all_seasons" in {b["key"] for b in game.badges(every_season, dex) if b["earned"]}


# ---------- still to find near you ----------

def test_still_to_find_is_commonest_uncaught_here_this_season(dex):
    from app.dex import TIER_ORDER
    everything = dex.still_to_find([], "30", "spring", limit=100)
    assert everything and all("spring" in dex.rarity[(e["species_id"], "30")] for e in everything)
    tiers = [TIER_ORDER.index(e["tier"]) for e in everything]
    assert tiers == sorted(tiers)  # most common first
    first = everything[0]["species_id"]
    caught = [{"id": 1, "species_id": first, "caught_at": "2026-04-01", "region": "30"}]
    assert first not in {e["species_id"] for e in dex.still_to_find(caught, "30", "spring")}
    assert len(dex.still_to_find([], "30", "spring")) == 5


def test_still_to_find_api(client):
    sign_up(client)
    assert len(client.get("/api/still-to-find?region=30").get_json()["species"]) <= 5
    assert client.get("/api/still-to-find?region=nowhere").status_code == 400


# ---------- upload location, password, deleting photos and accounts ----------

def test_upload_can_use_a_chosen_place_instead_of_the_photo_gps(config, dex):
    """use_photo_location=False (current location or a dropped pin): the
    lat/lon sent with the upload wins over the GPS saved in the file."""
    store.init_db(config["db_path"])
    user = store.create_user(config["db_path"], "pinner", "not-a-real-password", "Pin")
    flow = CatchFlow(config, dex)
    flow.start_identify(user, camera_jpeg(gps=AUSTIN), 31.76, -106.48, source="upload",
                        use_photo_location=False)
    with store.connect(config["db_path"]) as conn:
        row = conn.execute("SELECT latitude, longitude FROM pending").fetchone()
    assert (row["latitude"], row["longitude"]) == (31.76, -106.48)


def test_upload_location_field_reaches_the_catch_flow(client):
    sign_up(client)
    sent = client.post("/api/identify", content_type="multipart/form-data", data={
        "photo": (io.BytesIO(camera_jpeg(gps=AUSTIN)), "IMG_0002.jpg"), "source": "upload",
        "location": "pin", "lat": "29.42", "lon": "-98.49"})
    assert sent.status_code == 200


def test_a_dropped_pin_turns_back_into_the_same_place(map_config):
    """/api/region?x=&y= is the reverse of where a lat/lon is drawn."""
    from app.texas_map import build_map, project_point
    client = create_app(map_config).test_client()
    sign_up(client)
    drawing = build_map(map_config["regions_geojson"], map_config["outline_geojson"])
    x, y = project_point(drawing, *AUSTIN)
    found = client.get(f"/api/region?x={x}&y={y}").get_json()
    assert found["lat"] == pytest.approx(AUSTIN[0], abs=0.01)
    assert found["lon"] == pytest.approx(AUSTIN[1], abs=0.01)
    assert found["region"]["code"] == "30"  # Austin is in region 30 in the test shapes


def test_change_password_needs_the_current_one(client):
    sign_up(client)
    wrong = client.post("/api/password", json={"current": "not-it-at-all", "new": "another-made-up-pass"})
    assert wrong.status_code == 403
    assert client.post("/api/password", json={"current": "not-a-real-password", "new": "short"}).status_code == 400
    ok = client.post("/api/password", json={"current": "not-a-real-password", "new": "another-made-up-pass"})
    assert ok.status_code == 200
    client.post("/api/logout")
    assert client.post("/api/login", json={"username": "ranger_test", "password": "not-a-real-password"}).status_code == 401
    assert client.post("/api/login", json={"username": "ranger_test", "password": "another-made-up-pass"}).status_code == 200


def test_deleting_a_photo_removes_it_and_its_xp(client, config):
    sign_up(client)
    first, second = catch_one(client), catch_one(client)
    before = client.get("/api/profile").get_json()["level"]["xp"]
    photo_file = store.get_catch(config["db_path"], first["catch_id"])["photo_file"]
    assert client.delete(f"/api/catches/{first['catch_id']}").status_code == 200
    from pathlib import Path
    assert not Path(photo_file).exists()
    assert client.get(f"/api/photos/{first['catch_id']}").status_code == 404
    after = client.get("/api/profile").get_json()["level"]["xp"]
    assert after == before - first["xp"]
    assert client.delete(f"/api/catches/{first['catch_id']}").status_code == 404  # already gone
    assert second["catch_id"] != first["catch_id"]


def test_you_cannot_delete_someone_elses_photo(config):
    owner, other = create_app(config).test_client(), create_app(config).test_client()
    sign_up(owner, "owner_one")
    sign_up(other, "other_one")
    reveal = catch_one(owner)
    assert other.delete(f"/api/catches/{reveal['catch_id']}").status_code == 404
    assert store.get_catch(config["db_path"], reveal["catch_id"]) is not None


def test_deleting_the_account_needs_the_password_and_removes_everything(client, config):
    sign_up(client)
    reveal = catch_one(client)
    photo_file = store.get_catch(config["db_path"], reveal["catch_id"])["photo_file"]
    assert client.delete("/api/account", json={"password": "wrong-password-here"}).status_code == 403
    assert client.get("/api/profile").status_code == 200  # still there
    assert client.delete("/api/account", json={"password": "not-a-real-password"}).status_code == 200
    from pathlib import Path
    assert not Path(photo_file).exists()
    assert store.get_catch(config["db_path"], reveal["catch_id"]) is None
    assert client.get("/api/profile").status_code == 401  # logged out
    assert client.post("/api/login", json={"username": "ranger_test", "password": "not-a-real-password"}).status_code == 401
    # The username is free again.
    assert sign_up(client).status_code == 200
