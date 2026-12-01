"""Turn an uploaded picture into a small, safe profile picture.

What it does, and why:
  1. Opens the file and turns it the right way up (phones store rotation as
     a note in the file instead of rotating the pixels).
  2. Cuts the biggest square out of the middle, then shrinks it to 128 x 128.
     A profile picture is only ever shown small, so that is all we keep.
  3. Saves it as a NEW JPEG, built from the pixels only. Phone photos carry
     hidden notes (EXIF), including the GPS spot where they were taken; a
     selfie taken at home would otherwise publish the home address on the
     leaderboard. Re-encoding throws all of that away.
  4. Returns it as a data: URL (the image written out as text), small
     enough (a few KB) to keep right in the profile row.
"""
from __future__ import annotations

import base64
import io

from PIL import Image, ImageOps, UnidentifiedImageError

SIZE = 128
MAX_DATA_URL = 40_000  # characters; the database refuses anything longer (schema.sql)


class NotAPicture(ValueError):
    """The upload isn't an image we can open."""


def make_profile_photo(photo_bytes: bytes) -> str:
    try:
        image = Image.open(io.BytesIO(photo_bytes))
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise NotAPicture("That file isn't a picture we can open.") from error
    image = ImageOps.fit(image, (SIZE, SIZE))  # centre square crop + resize in one step
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=80)  # no exif= argument: nothing hidden is written
    data_url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    if len(data_url) > MAX_DATA_URL:  # can't really happen at 128 px, but never store junk
        raise NotAPicture("That picture is too large.")
    return data_url
