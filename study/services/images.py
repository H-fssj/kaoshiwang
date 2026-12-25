from __future__ import annotations

import io
import uuid
from pathlib import Path

import pillow_heif
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import UploadedFile
from PIL import Image, ImageOps, UnidentifiedImageError

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = 50_000_000

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "HEIC"}
MAX_PIXELS = 50_000_000


class ImageUploadError(ValueError):
    """Raised when an uploaded image is not acceptable."""


def _check_bytes(data: bytes) -> str:
    if not data:
        raise ImageUploadError("图片文件为空。")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image_format = (image.format or "").upper()
            width, height = image.size
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ImageUploadError("无法识别图片内容，请确认图片没有损坏。") from exc

    if image_format not in ALLOWED_FORMATS:
        raise ImageUploadError("仅支持 JPG、PNG、WebP 和 HEIC 图片。")
    if width <= 0 or height <= 0:
        raise ImageUploadError("图片尺寸无效。")
    if width * height > MAX_PIXELS:
        raise ImageUploadError("图片分辨率过大，请压缩后再上传。")
    return image_format


def _check_size(size: int, max_bytes: int | None = None) -> None:
    limit = max_bytes or settings.MAX_IMAGE_SIZE_BYTES
    if size > limit:
        mb = limit / (1024 * 1024)
        raise ImageUploadError(f"单张图片不能超过 {mb:g} MB。")


def validate_image_bytes(data: bytes, max_bytes: int | None = None) -> str:
    """Validate image bytes and return the detected Pillow format."""
    _check_size(len(data), max_bytes)
    return _check_bytes(data)


def validate_image_path(path: Path, max_bytes: int | None = None) -> str:
    """Validate an image on disk without placing it into media storage yet."""
    if not path.is_file():
        raise ImageUploadError("找不到引用的图片文件。")
    _check_size(path.stat().st_size, max_bytes)
    return _check_bytes(path.read_bytes())


def _to_rgb_with_white(image: Image.Image) -> Image.Image:
    if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def _encode(image: Image.Image, image_format: str) -> tuple[bytes, str]:
    out = io.BytesIO()
    if image_format in {"JPEG", "HEIF", "HEIC"}:
        image = _to_rgb_with_white(image)
        image.save(out, format="JPEG", quality=90, optimize=True, progressive=True)
        return out.getvalue(), ".jpg"
    if image_format == "PNG":
        if image.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16"}:
            image = image.convert("RGBA")
        image.save(out, format="PNG", optimize=True)
        return out.getvalue(), ".png"
    if image_format == "WEBP":
        if image.mode not in {"RGB", "RGBA"}:
            image = image.convert("RGBA")
        image.save(out, format="WEBP", quality=86, method=6)
        return out.getvalue(), ".webp"
    raise ImageUploadError("不支持的图片格式。")


def save_image_bytes(
    data: bytes,
    *,
    folder: str,
    max_dimension: int | None = None,
) -> str:
    """Validate, normalize and persist image bytes. Returns a media URL."""
    image_format = validate_image_bytes(data)
    with Image.open(io.BytesIO(data)) as raw:
        raw.load()
        image = ImageOps.exif_transpose(raw)
        if max_dimension and (image.width > max_dimension or image.height > max_dimension):
            image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
        payload, extension = _encode(image, image_format)

    relative_path = f"{folder.strip('/')}/{uuid.uuid4().hex}{extension}"
    default_storage.save(relative_path, ContentFile(payload))
    return f"{settings.MEDIA_URL}{relative_path}"


def save_uploaded_image(
    uploaded_file: UploadedFile,
    *,
    folder: str,
    max_dimension: int | None = None,
) -> str:
    _check_size(uploaded_file.size)
    data = uploaded_file.read()
    _check_size(len(data))
    return save_image_bytes(data, folder=folder, max_dimension=max_dimension)


def save_local_image(
    path: Path,
    *,
    folder: str,
    max_dimension: int | None = None,
) -> str:
    if not path.is_file():
        raise ImageUploadError("找不到引用的图片文件。")
    _check_size(path.stat().st_size)
    data = path.read_bytes()
    _check_size(len(data))
    return save_image_bytes(data, folder=folder, max_dimension=max_dimension)


def delete_media_url(url: str) -> None:
    """Best-effort removal of a file previously saved by this module."""
    prefix = settings.MEDIA_URL
    if not url or not url.startswith(prefix):
        return
    relative_path = url[len(prefix) :].lstrip("/")
    if relative_path:
        default_storage.delete(relative_path)


def read_image_for_preview(data: bytes) -> None:
    """Kept for callers that only need validation semantics."""
    validate_image_bytes(data)
