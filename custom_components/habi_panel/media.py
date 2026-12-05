"""Cover-art delivery for media cards.

The panel draws a media card; Home Assistant fetches the current track's
artwork from the card's ``media_player`` entity, normalises it to a small
square JPEG, and streams it in chunked ``habi_panel/media`` frames.
Everything here is best-effort: a missing entity, an unavailable player,
or a failing image fetch leaves the panel showing whatever artwork it
had.

The wire format is documented in ``docs/ha-integration.md`` -> "Media
artwork". Raw chunks are capped at ``const.MEDIA_CHUNK_BYTES``; the image
is resized to fit ``const.MEDIA_IMAGE_MAX`` and padded/letterboxed to a
square so the firmware's square canvas cannot distort it.

The cache identity is computed from the ``State`` alone (no entity
lookup, no network), so callers can decide whether artwork needs fetching
before they start a task. Pillow decoding and encoding runs in Home
Assistant's executor, never on the event loop.
"""

from __future__ import annotations

import hashlib
import io
import logging
from dataclasses import dataclass
from typing import Final
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from homeassistant.components import media_player
from homeassistant.core import HomeAssistant, State
from PIL import Image, ImageOps

from . import const

_LOGGER = logging.getLogger(__name__)

JPEG_QUALITY: Final = 85
# A hard cap before Pillow decodes anything. Album art is normally far
# smaller; this rejects decompression bombs and absurd provider payloads.
MAX_IMAGE_BYTES: Final = 16 * 1024 * 1024
MAX_IMAGE_PIXELS: Final = 20_000_000
# Neutral letterbox colour, dark enough to blend with the panel chrome.
PAD_COLOR: Final = (32, 32, 32)
SKIP_STATES: Final = frozenset({"unavailable", "unknown"})
TRACK_KEYS: Final = (
    "media_title",
    "media_artist",
    "media_album_name",
    "media_content_id",
    "media_track",
    "media_series_title",
    "media_season",
    "media_episode",
)
# Query parameters that rotate without changing the image. Stripping them
# keeps a token refresh from looking like new artwork.
VOLATILE_QUERY_KEYS: Final = frozenset(
    {
        "access_token",
        "auth",
        "authorization",
        "exp",
        "expires",
        "expiry",
        "key-pair-id",
        "policy",
        "sig",
        "signature",
        "token",
        "x-amz-credential",
        "x-amz-date",
        "x-amz-expires",
        "x-amz-security-token",
        "x-amz-signature",
        "x-amz-signedheaders",
    }
)


@dataclass(frozen=True, slots=True)
class Artwork:
    """One track's artwork, already JPEG-encoded for the panel.

    ``key`` identifies the source image and track so an unchanged track
    is not re-sent. It is a digest, never the image URL (which may carry
    an access token).
    """

    key: str
    data: bytes
    mime: str = const.MEDIA_MIME


def _stable_url(url: str) -> str:
    """Drop volatile query/signature parts so tokens do not change identity."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in VOLATILE_QUERY_KEYS
    ]
    query.sort()
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _identity(state: State, image_url: str | None) -> str:
    """A stable digest of the image source plus the current track."""
    parts = [_stable_url(image_url or "")]
    parts.extend(str(state.attributes.get(key, "")) for key in TRACK_KEYS)
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def identity_from_state(state: State | None) -> str | None:
    """The candidate artwork identity, cheap enough to compute per update.

    Returns ``None`` when the entity is missing or unavailable, so no fetch
    is scheduled. Progress/position attribute changes do not alter this
    identity; only a new track (or a different stable image URL) does.
    """
    if state is None or state.state in SKIP_STATES:
        return None
    image_url = state.attributes.get("entity_picture")
    if not isinstance(image_url, str):
        image_url = None
    return _identity(state, image_url)


def _flatten(image: Image.Image) -> Image.Image:
    """Drop alpha onto white so JPEG encoding cannot produce black fringes."""
    if image.mode in {"RGBA", "LA"} or (
        image.mode == "P" and "transparency" in image.info
    ):
        converted = image.convert("RGBA")
        background = Image.new("RGB", converted.size, (255, 255, 255))
        background.paste(converted, mask=converted.getchannel("A"))
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def encode_artwork(data: bytes) -> bytes | None:
    """Fit inside the panel square, pad to 320x320, and JPEG-encode.

    Runs in an executor. Returns ``None`` for oversized or undecodable
    input. The size check happens on the image header before any pixels
    are decoded or resized.
    """
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as opened:
            width, height = opened.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                return None
            image = _flatten(ImageOps.exif_transpose(opened))
            image.thumbnail(
                (const.MEDIA_IMAGE_MAX, const.MEDIA_IMAGE_MAX),
                Image.Resampling.LANCZOS,
            )
            canvas = Image.new(
                "RGB",
                (const.MEDIA_IMAGE_MAX, const.MEDIA_IMAGE_MAX),
                PAD_COLOR,
            )
            canvas.paste(
                image,
                (
                    (const.MEDIA_IMAGE_MAX - image.width) // 2,
                    (const.MEDIA_IMAGE_MAX - image.height) // 2,
                ),
            )
            output = io.BytesIO()
            canvas.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return output.getvalue()
    except Exception:  # provider bytes are untrusted
        return None


def split_chunks(data: bytes) -> list[bytes]:
    """Split encoded artwork into raw chunks within the protocol cap."""
    return [
        data[offset : offset + const.MEDIA_CHUNK_BYTES]
        for offset in range(0, len(data), const.MEDIA_CHUNK_BYTES)
    ]


async def async_get_artwork(
    hass: HomeAssistant,
    entity_id: str,
    identity: str | None = None,
) -> Artwork | None:
    """Current artwork for a media player, normalised and ready to send.

    ``identity`` is the candidate computed by :func:`identity_from_state`
    before scheduling; passing it in guarantees the returned key is the
    same value the cache was checked against. Returns ``None`` quietly
    when the entity is missing, disabled, unavailable, has no image, or
    the provider raises. The image URL is never logged.
    """
    state = hass.states.get(entity_id)
    if state is None or state.state in SKIP_STATES:
        return None
    if identity is None:
        identity = identity_from_state(state)
    if identity is None:
        return None

    component = hass.data.get(media_player.DATA_COMPONENT)
    if component is None:
        return None
    entity = component.get_entity(entity_id)
    if entity is None:
        return None

    try:
        image, _content_type = await entity.async_get_media_image()
    except Exception:  # provider code is untrusted
        _LOGGER.debug("Media artwork fetch failed for %s", entity_id)
        return None
    if not image:
        return None

    encoded = await hass.async_add_executor_job(encode_artwork, image)
    if encoded is None:
        _LOGGER.debug("Media artwork for %s could not be decoded", entity_id)
        return None

    return Artwork(key=identity, data=encoded)
