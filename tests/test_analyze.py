"""Endpoint tests. The model is always faked, so these are free and offline."""

import logging
from datetime import datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from helpers import FakeProvider, call
from snap_action.agent import build_prompt
from snap_action.app import create_app
from snap_action.config import Settings
from snap_action.images import MAX_EDGE, prepare_image
from snap_action.providers.base import ProviderError

TOKEN = "test-token-0123456789"
AUTH = {"X-Auth-Token": TOKEN}


def make_client(provider, backup=None, **overrides):
    settings = Settings(
        _env_file=None, api_token=TOKEN, gemini_api_key="unused", **overrides
    )
    providers = [provider] if backup is None else [provider, backup]
    return TestClient(create_app(settings, providers))


def image_bytes(fmt="JPEG", size=(80, 40), **save_options):
    buffer = BytesIO()
    Image.new("RGB", size, "white").save(buffer, fmt, **save_options)
    return buffer.getvalue()


def post(client, data=None, headers=AUTH, key="file"):
    data = image_bytes() if data is None else data
    return client.post("/analyze", files={key: ("flyer", data)}, headers=headers)


@pytest.mark.parametrize("headers", [{}, {"X-Auth-Token": "wrong"}])
def test_rejects_missing_or_wrong_token(headers):
    provider = FakeProvider()
    assert post(make_client(provider), headers=headers).status_code == 401
    assert provider.sessions == []


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "HEIF"])
def test_returns_actions_for_any_form_key_and_format(fmt):
    provider = FakeProvider()
    response = post(make_client(provider), image_bytes(fmt), key="anything")
    assert response.status_code == 200
    body = response.json()
    assert body["actions"][0]["type"] == "calendar_event"
    assert body["actions"][0]["title"] == "Bake Sale"
    assert body["notice"] == ""
    # The provider always receives a JPEG, whatever was uploaded.
    assert provider.sessions[0]["image_jpeg"].startswith(b"\xff\xd8")


def test_rejects_declared_oversize_upload():
    provider = FakeProvider()
    client = make_client(provider, max_upload_bytes=1000)
    assert post(client, b"x" * 2000).status_code == 413
    assert provider.sessions == []


def test_rejects_oversize_stream_without_content_length():
    provider = FakeProvider()
    client = make_client(provider, max_upload_bytes=1000)

    def body():
        yield b'--B\r\nContent-Disposition: form-data; name="f"; filename="a"\r\n\r\n'
        for _ in range(10):
            yield b"x" * 500
        yield b"\r\n--B--\r\n"

    headers = AUTH | {"Content-Type": "multipart/form-data; boundary=B"}
    response = client.post("/analyze", content=body(), headers=headers)
    assert response.status_code == 413
    assert provider.sessions == []


def test_upload_above_one_megabyte_is_accepted():
    # Larger than Starlette's default in-memory threshold.
    data = image_bytes("BMP", (800, 800))
    assert len(data) > 1024 * 1024
    assert post(make_client(FakeProvider()), data).status_code == 200


def test_rejects_non_image():
    provider = FakeProvider()
    assert post(make_client(provider), b"not an image").status_code == 415
    assert provider.sessions == []


def test_rejects_request_without_a_file():
    client = make_client(FakeProvider())
    assert client.post("/analyze", data={"a": "b"}, headers=AUTH).status_code == 422
    response = client.post("/analyze", files={"a": (None, "text")}, headers=AUTH)
    assert response.status_code == 422


def test_no_valid_action_is_a_502():
    bad = call(arguments={"title": ""})
    response = post(make_client(FakeProvider([[bad], [bad]])))
    assert response.status_code == 502


@pytest.mark.parametrize(
    "vendor_status, expected", [(429, 429), (503, 503), (500, 502), (None, 502)]
)
def test_provider_errors(vendor_status, expected):
    provider = FakeProvider(error=ProviderError("secret detail", vendor_status))
    response = post(make_client(provider))
    assert response.status_code == expected
    assert "secret detail" not in response.text


def test_logs_latency_and_tokens(caplog):
    with caplog.at_level(logging.INFO, logger="snap_action"):
        post(make_client(FakeProvider()))
    assert "status=ok" in caplog.text
    assert "total_ms=" in caplog.text
    # Two model turns of 125 tokens each.
    assert "steps=2" in caplog.text
    assert "total_tokens=250" in caplog.text


def test_nothing_is_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    post(make_client(FakeProvider()))
    assert list(tmp_path.iterdir()) == []


def test_prompt_contains_date_and_timezone():
    prompt = build_prompt(datetime(2026, 11, 27, 9, 30), "America/New_York")
    assert "Friday, November 27, 2026" in prompt
    assert "America/New_York" in prompt


def test_prepare_image_rotates_resizes_and_strips_metadata():
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: rotate 90 degrees
    exif[0x010F] = "Apple"  # camera maker
    prepared = prepare_image(image_bytes(size=(4000, 2000), exif=exif))
    with Image.open(BytesIO(prepared)) as result:
        assert result.size == (MAX_EDGE // 2, MAX_EDGE)
        assert dict(result.getexif()) == {}
