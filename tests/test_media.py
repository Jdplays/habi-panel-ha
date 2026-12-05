"""Media-card cover art: normalisation and provider integration."""

from __future__ import annotations

import io
import struct
import zlib
from unittest.mock import AsyncMock, patch

from homeassistant.components import media_player
from homeassistant.core import HomeAssistant
from PIL import Image

from custom_components.habi_panel import const, media


def _png(width: int, height: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), (20, 80, 160)).save(output, format="PNG")
    return output.getvalue()


def _png_without_pixels(width: int, height: int) -> bytes:
    """A header-only PNG: enough for Pillow to report a huge size."""

    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def _jpeg_size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        return image.size


def _pixels(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def _close(actual: tuple[int, ...], expected: tuple[int, ...]) -> bool:
    return sum(abs(a - b) for a, b in zip(actual, expected, strict=True)) < 30


def test_encode_artwork_fits_square_art() -> None:
    encoded = media.encode_artwork(_png(800, 800))
    assert encoded is not None
    assert _jpeg_size(encoded) == (320, 320)
    with Image.open(io.BytesIO(encoded)) as image:
        assert image.format == "JPEG"


def test_encode_artwork_pads_wide_art_to_a_square() -> None:
    encoded = media.encode_artwork(_png(1000, 400))
    assert encoded is not None
    image = _pixels(encoded)
    assert image.size == (320, 320)
    # 1000x400 scales to 320x128 and is centred: rows 0..95 and 224..319
    # are neutral letterboxing, the middle row is the artwork.
    assert _close(image.getpixel((0, 0)), media.PAD_COLOR)
    assert _close(image.getpixel((160, 0)), media.PAD_COLOR)
    assert _close(image.getpixel((160, 160)), (20, 80, 160))
    assert _close(image.getpixel((160, 319)), media.PAD_COLOR)


def test_encode_artwork_centres_small_art_on_a_square() -> None:
    encoded = media.encode_artwork(_png(64, 64))
    assert encoded is not None
    image = _pixels(encoded)
    assert image.size == (320, 320)
    assert _close(image.getpixel((0, 0)), media.PAD_COLOR)
    assert _close(image.getpixel((160, 160)), (20, 80, 160))


def test_encode_artwork_rejects_unknown_bytes() -> None:
    assert media.encode_artwork(b"not an image") is None


def test_encode_artwork_rejects_absurd_dimensions_before_decode() -> None:
    # 6000x6000 = 36 MP, above MAX_IMAGE_PIXELS; the header alone is enough.
    assert media.encode_artwork(_png_without_pixels(6000, 6000)) is None


def test_encode_artwork_rejects_absurd_payload_size() -> None:
    assert media.encode_artwork(b"x" * (media.MAX_IMAGE_BYTES + 1)) is None


def test_split_chunks_respects_the_protocol_cap() -> None:
    chunks = media.split_chunks(b"x" * (const.MEDIA_CHUNK_BYTES * 2 + 10))
    assert [len(chunk) for chunk in chunks] == [
        const.MEDIA_CHUNK_BYTES,
        const.MEDIA_CHUNK_BYTES,
        10,
    ]


class _FakePlayer:
    """The tiny slice of MediaPlayerEntity the artwork fetch uses."""

    def __init__(self, data: bytes | None, content_type: str = "image/png") -> None:
        self.media_image_url = "https://example.invalid/art.png"
        self._data = data
        self._content_type = content_type
        self.calls = 0

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        self.calls += 1
        return self._data, self._content_type


class _FakeComponent:
    def __init__(self, player: _FakePlayer | None) -> None:
        self._player = player

    def get_entity(self, entity_id: str) -> _FakePlayer | None:
        return self._player


def _install(hass: HomeAssistant, monkeypatch, player: _FakePlayer | None) -> None:
    monkeypatch.setitem(hass.data, media_player.DATA_COMPONENT, _FakeComponent(player))


async def test_missing_entity_is_a_no_op(hass: HomeAssistant) -> None:
    assert await media.async_get_artwork(hass, "media_player.missing") is None


async def test_unavailable_entity_is_a_no_op(hass: HomeAssistant) -> None:
    hass.states.async_set("media_player.living_room", "unavailable")
    assert await media.async_get_artwork(hass, "media_player.living_room") is None


def test_identity_from_state_is_cheap_and_skips_unavailable(
    hass: HomeAssistant,
) -> None:
    assert media.identity_from_state(None) is None
    hass.states.async_set("media_player.living_room", "unavailable")
    state = hass.states.get("media_player.living_room")
    assert media.identity_from_state(state) is None


def test_identity_ignores_rotating_url_tokens(hass: HomeAssistant) -> None:
    def identity(token: str, cache: str, title: str = "Blue in Green") -> str | None:
        hass.states.async_set(
            "media_player.living_room",
            "playing",
            {
                "entity_picture": (
                    "https://example.invalid/art.png"
                    f"?token={token}&cache={cache}&size=large"
                ),
                "media_title": title,
                "media_artist": "Miles Davis",
            },
        )
        return media.identity_from_state(hass.states.get("media_player.living_room"))

    first = identity("abc", "cover1")
    assert first is not None
    assert identity("def", "cover1") == first
    assert identity("def", "cover2") != first
    assert identity("def", "cover1", title="So What") != first


async def test_disabled_entity_is_a_no_op(hass: HomeAssistant, monkeypatch) -> None:
    hass.states.async_set("media_player.living_room", "playing")
    _install(hass, monkeypatch, None)
    assert await media.async_get_artwork(hass, "media_player.living_room") is None


async def test_missing_image_is_a_no_op(hass: HomeAssistant, monkeypatch) -> None:
    hass.states.async_set("media_player.living_room", "playing")
    _install(hass, monkeypatch, _FakePlayer(None))
    assert await media.async_get_artwork(hass, "media_player.living_room") is None


async def test_provider_error_is_a_no_op(hass: HomeAssistant, monkeypatch) -> None:
    hass.states.async_set("media_player.living_room", "playing")
    player = _FakePlayer(b"")
    player.async_get_media_image = AsyncMock(side_effect=RuntimeError("boom"))
    _install(hass, monkeypatch, player)
    assert await media.async_get_artwork(hass, "media_player.living_room") is None


async def test_artwork_key_tracks_the_current_media(
    hass: HomeAssistant, monkeypatch
) -> None:
    hass.states.async_set(
        "media_player.living_room",
        "playing",
        {"media_title": "Blue in Green", "media_artist": "Miles Davis"},
    )
    player = _FakePlayer(_png(640, 640))
    _install(hass, monkeypatch, player)

    first = await media.async_get_artwork(hass, "media_player.living_room")
    assert first is not None
    assert first.mime == "image/jpeg"
    assert _jpeg_size(first.data) == (320, 320)

    same = await media.async_get_artwork(hass, "media_player.living_room")
    assert same is not None
    assert same.key == first.key

    hass.states.async_set(
        "media_player.living_room",
        "playing",
        {"media_title": "So What", "media_artist": "Miles Davis"},
    )
    other = await media.async_get_artwork(hass, "media_player.living_room")
    assert other is not None
    assert other.key != first.key
    assert player.calls == 3


async def test_artwork_key_does_not_expose_the_image_url(
    hass: HomeAssistant, monkeypatch
) -> None:
    hass.states.async_set(
        "media_player.living_room",
        "playing",
        {
            "entity_picture": "https://example.invalid/art.png?token=secret&cache=cover1",
            "media_title": "Blue in Green",
        },
    )
    _install(hass, monkeypatch, _FakePlayer(_png(64, 64)))

    first = await media.async_get_artwork(hass, "media_player.living_room")
    assert first is not None
    assert len(first.key) == 64
    assert "secret" not in first.key
    assert "example.invalid" not in first.key

    hass.states.async_set(
        "media_player.living_room",
        "playing",
        {
            "entity_picture": "https://example.invalid/art.png?token=rotated&cache=cover1",
            "media_title": "Blue in Green",
        },
    )
    second = await media.async_get_artwork(hass, "media_player.living_room")
    assert second is not None
    assert second.key == first.key


async def test_encoding_runs_in_the_executor(hass: HomeAssistant, monkeypatch) -> None:
    hass.states.async_set("media_player.living_room", "playing")
    _install(hass, monkeypatch, _FakePlayer(_png(64, 64)))

    with patch.object(
        hass,
        "async_add_executor_job",
        wraps=hass.async_add_executor_job,
    ) as executor:
        artwork = await media.async_get_artwork(hass, "media_player.living_room")

    assert artwork is not None
    executor.assert_called_once()
    assert executor.call_args.args[0] is media.encode_artwork
