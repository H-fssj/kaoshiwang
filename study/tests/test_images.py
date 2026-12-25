from __future__ import annotations

import io
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from study.services.images import (
    ImageUploadError,
    delete_media_url,
    save_image_bytes,
    save_uploaded_image,
)
from study.tests.helpers import png_bytes


def _stored_path(settings, url: str) -> Path:
    return Path(settings.MEDIA_ROOT) / url.removeprefix(settings.MEDIA_URL)


def test_png_upload_is_saved_and_url_returned(settings):
    url = save_uploaded_image(
        SimpleUploadedFile("photo.png", png_bytes(), content_type="image/png"),
        folder="answers",
    )
    assert url.startswith("/media/answers/")
    assert url.endswith(".png")
    path = _stored_path(settings, url)
    assert path.is_file()
    with Image.open(path) as image:
        assert image.format == "PNG"


def test_jpeg_and_webp_exif_and_size_are_normalized(settings):
    buffer = io.BytesIO()
    Image.new("RGB", (600, 300), (200, 100, 80)).save(buffer, format="JPEG")
    data = buffer.getvalue()
    url = save_image_bytes(data, folder="questions", max_dimension=200)
    path = _stored_path(settings, url)
    with Image.open(path) as image:
        assert image.format == "JPEG"
        assert max(image.size) <= 200

    buffer = io.BytesIO()
    Image.new("RGBA", (40, 40), (10, 20, 30, 128)).save(buffer, format="WEBP")
    url = save_image_bytes(buffer.getvalue(), folder="answers")
    assert url.endswith(".webp")


def test_heic_is_converted_to_jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (30, 30), (1, 2, 3)).save(buffer, format="HEIF")
    url = save_image_bytes(buffer.getvalue(), folder="answers")
    assert url.endswith(".jpg")


def test_invalid_image_uploads_are_rejected():
    with pytest.raises(ImageUploadError):
        save_image_bytes(b"not an image", folder="answers")
    with pytest.raises(ImageUploadError):
        save_image_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            folder="questions",
        )


def test_oversized_image_is_rejected(settings):
    settings.MAX_IMAGE_SIZE_BYTES = 10
    with pytest.raises(ImageUploadError):
        save_uploaded_image(
            SimpleUploadedFile("photo.png", png_bytes(), content_type="image/png"),
            folder="answers",
        )


def test_delete_media_url_removes_saved_file(settings):
    url = save_uploaded_image(
        SimpleUploadedFile("photo.png", png_bytes(), content_type="image/png"),
        folder="answers",
    )
    path = _stored_path(settings, url)
    assert path.is_file()
    delete_media_url(url)
    assert not path.exists()
