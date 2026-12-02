"""Photo quality checks that run BEFORE the ID model.

Each check that fails returns a small dict the app shows to the user:
    {"code": ..., "title": ..., "message": ..., "tip": ...}
written in plain language (what went wrong, and what to do about it).
check_photo() returns None when the photo is good enough to identify.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from PIL import Image, ImageFilter, ImageStat

MIN_SIDE_PIXELS = 240      # smaller than this and there is nothing to look at
TOO_DARK = 30              # average brightness, 0 (black) to 255 (white)
TOO_BRIGHT = 235
BLUR_CUTOFF = 45.0         # sharpness score below this counts as blurry
CHECK_SIZE = 512           # shrink to this before measuring, so every phone gives similar numbers

# The Laplacian: for every pixel, "how different am I from my 4 neighbours?"
# A sharp photo has crisp edges, so many pixels differ a lot from their
# neighbours. A blurry photo is smooth, so almost none do.
_LAPLACIAN = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128)


def sharpness(image: Image.Image) -> float:
    """Variance of the Laplacian: one number for how much crisp detail a
    photo has. High = sharp, near zero = blurry (or a blank wall)."""
    gray = image.convert("L")
    gray.thumbnail((CHECK_SIZE, CHECK_SIZE))
    edges = gray.filter(_LAPLACIAN)
    # Variance = how spread out the edge values are. All-smooth gives ~0.
    return ImageStat.Stat(edges).var[0]


def brightness(image: Image.Image) -> float:
    gray = image.convert("L")
    gray.thumbnail((CHECK_SIZE, CHECK_SIZE))
    return ImageStat.Stat(gray).mean[0]


def check_photo(image: Image.Image) -> dict | None:
    if min(image.size) < MIN_SIDE_PIXELS:
        return {
            "code": "too_small",
            "title": "That photo is too small",
            "message": "There aren't enough pixels in this picture to make out an animal.",
            "tip": "Take the photo again with the camera.",
        }
    light = brightness(image)
    if light < TOO_DARK:
        return {
            "code": "too_dark",
            "title": "It's too dark to see",
            "message": "This photo is almost black, so the animal doesn't show up.",
            "tip": "Move to better light or turn on your flash, then try again.",
        }
    if light > TOO_BRIGHT:
        return {
            "code": "too_bright",
            "title": "That photo is washed out",
            "message": "There is so much glare that the animal's details are gone.",
            "tip": "Turn so the sun is behind you, then try again.",
        }
    if sharpness(image) < BLUR_CUTOFF:
        return {
            "code": "blurry",
            "title": "That one came out blurry",
            "message": "The picture is too soft to tell one animal from another.",
            "tip": "Hold your phone still, tap the animal to focus, and take it again.",
        }
    return None


# Shown when the photo is fine but the model can't settle on a species.
TOO_FAR = {
    "code": "too_far",
    "title": "The animal is too far away",
    "message": "We can see something in the middle of the photo, but it's too small "
               "in the frame to be sure what it is.",
    "tip": "Move closer if it's safe, or zoom in until the animal fills about half the screen.",
}
NOT_CLEAR = {
    "code": "not_clear",
    "title": "We couldn't make out an animal",
    "message": "Nothing in this photo matches a Texas animal clearly enough. It may be "
               "hidden, too far away, or facing away from the camera.",
    "tip": "Try to get the whole animal in view, in good light, with nothing in front of it.",
}
NOT_A_PHOTO = {
    "code": "not_a_photo",
    "title": "That photo didn't come through",
    "message": "We couldn't open what the camera sent as a picture.",
    "tip": "Take the photo again.",
}
DUPLICATE = {
    "code": "duplicate",
    "title": "You've already logged this photo",
    "message": "This exact picture is already in your collection.",
    "tip": "Each catch needs a fresh photo. Go find another one!",
}


# ---------- uploaded photos (only offered when the camera can't open) ----------
#
# A live camera photo is taken by our page, so we know it was taken just now.
# An uploaded file could be anything, including a picture saved from Google
# Images. So an upload must carry the "camera notes" (EXIF metadata) that a
# phone or camera writes into every photo it takes:
#   - which camera made it (Make / Model), and
#   - when it was taken (DateTimeOriginal), no more than UPLOAD_MAX_AGE_DAYS ago.
# Pictures saved from the web, screenshots and most edited images have these
# notes stripped, so they are refused.
#
# Honest limit: EXIF is just text inside the file, so a determined person can
# fake it. This stops casual copying from the web, not a forger.

UPLOAD_MAX_AGE_DAYS = 7  # a journal entry is something you saw this week

# EXIF tag numbers (fixed by the EXIF standard).
_MAKE, _MODEL = 271, 272
_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825
_DATE_TAKEN = 36867  # DateTimeOriginal, written as "YYYY:MM:DD HH:MM:SS"
_GPS_LAT_REF, _GPS_LAT, _GPS_LON_REF, _GPS_LON = 1, 2, 3, 4


def _gps_degrees(dms, ref) -> float | None:
    """EXIF stores a coordinate as (degrees, minutes, seconds) plus N/S/E/W."""
    try:
        degrees = float(dms[0]) + float(dms[1]) / 60 + float(dms[2]) / 3600
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return None
    return -degrees if str(ref).upper() in ("S", "W") else degrees


def read_upload_metadata(image: Image.Image) -> dict:
    """{"camera": "Apple iPhone 15" or "", "taken": datetime or None,
    "latitude": float or None, "longitude": float or None}.
    Must be given the image straight from Image.open(), before any convert()."""
    exif = image.getexif()
    camera = " ".join(str(exif.get(t, "")).strip("\x00 ") for t in (_MAKE, _MODEL)).strip()
    taken = None
    raw_date = exif.get_ifd(_EXIF_IFD).get(_DATE_TAKEN)
    if raw_date:
        try:
            taken = datetime.strptime(str(raw_date).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            taken = None
    gps = exif.get_ifd(_GPS_IFD)
    lat = lon = None
    if _GPS_LAT in gps and _GPS_LON in gps:
        lat = _gps_degrees(gps[_GPS_LAT], gps.get(_GPS_LAT_REF, "N"))
        lon = _gps_degrees(gps[_GPS_LON], gps.get(_GPS_LON_REF, "E"))
        if lat is None or lon is None or (lat == 0 and lon == 0):
            lat = lon = None  # (0, 0) is what some apps write for "no location"
    return {"camera": camera, "taken": taken, "latitude": lat, "longitude": lon}


def check_upload(meta: dict, now: datetime) -> dict | None:
    """None if an uploaded photo looks like it came off a camera recently.
    `now` is passed in (not read here) so tests can fix the date."""
    if not meta["camera"] or meta["taken"] is None:
        return NOT_FROM_CAMERA
    # A day of slack each way covers time zones: the camera writes local
    # time with no zone, and the server runs on UTC.
    if not now - timedelta(days=UPLOAD_MAX_AGE_DAYS + 1) <= meta["taken"] <= now + timedelta(days=1):
        return TOO_OLD
    return None


NOT_FROM_CAMERA = {
    "code": "not_from_camera",
    "title": "We can't tell this came from a camera",
    "message": "This picture has no camera details in it. Pictures saved from the web, "
               "screenshots and edited photos can't go in the journal.",
    "tip": "Upload the original photo your phone or camera took, not a copy or a download.",
}
TOO_OLD = {
    "code": "too_old",
    "title": f"Only photos from the last {UPLOAD_MAX_AGE_DAYS} days",
    "message": "Your journal is for animals you've seen recently, and this photo is older than that "
               "(or its date is wrong).",
    "tip": "Upload a photo you took this week, or use the camera when it's working.",
}
