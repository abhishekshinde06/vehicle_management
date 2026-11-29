"""Private S3 photo storage, image validation, and presigned URL helpers."""

import io
import logging
from pathlib import PurePosixPath
from typing import Any, Dict, Tuple

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import settings

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_FORMATS = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
}
PHOTO_KEY_PREFIX = "fuel-photos/"
_s3_client = None


class StorageError(Exception):
    """Raised when the configured S3 storage backend fails."""


class ImageValidationError(Exception):
    """Raised when uploaded file content is empty, corrupted, or unsupported."""


class ImageTooLargeError(Exception):
    """Raised when uploaded file exceeds maximum allowed byte size."""


class PhotoNotFoundError(Exception):
    """Raised when a stored S3 object cannot be located."""


def validate_image_bytes(
    contents: bytes,
    max_bytes: int | None = None,
) -> Tuple[str, str]:
    limit = max_bytes if max_bytes is not None else settings.MAX_IMAGE_SIZE_BYTES
    if not contents:
        raise ImageValidationError("Uploaded image file is empty.")
    if len(contents) > limit:
        max_mb = round(limit / (1024 * 1024), 2)
        raise ImageTooLargeError(
            f"Image file exceeds the maximum allowed size of {max_mb:g} MB."
        )

    try:
        with Image.open(io.BytesIO(contents)) as image:
            detected_format = (image.format or "").upper()
            image.verify()
        if detected_format not in ALLOWED_IMAGE_FORMATS:
            raise ImageValidationError(
                f"Unsupported image format '{detected_format or 'unknown'}'. "
                "Allowed formats: JPEG, PNG, WEBP."
            )
        with Image.open(io.BytesIO(contents)) as image:
            ImageOps.exif_transpose(image)
            image.load()
    except ImageValidationError:
        raise
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise ImageValidationError(
            "Invalid or corrupted image file. Upload a valid JPEG, PNG, or WEBP image."
        ) from exc

    return ALLOWED_IMAGE_FORMATS[detected_format]


def _validate_s3_config() -> None:
    missing = [
        name
        for name, value in (
            ("S3_BUCKET_NAME", settings.S3_BUCKET_NAME),
            ("AWS_REGION", settings.AWS_REGION),
        )
        if not value
    ]
    if bool(settings.AWS_ACCESS_KEY_ID) != bool(settings.AWS_SECRET_ACCESS_KEY):
        missing.append("AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY (both or neither)")
    if missing:
        raise StorageError(f"S3 storage is not configured; missing: {', '.join(missing)}")


def get_s3_client():
    """Create the S3 client using explicit credentials or the AWS credential chain."""
    global _s3_client
    _validate_s3_config()
    if _s3_client is None:
        try:
            import boto3
        except ImportError as exc:
            raise StorageError("S3 storage requires boto3 to be installed.") from exc

        client_kwargs: dict[str, Any] = {"region_name": settings.AWS_REGION}
        if settings.AWS_ACCESS_KEY_ID:
            client_kwargs.update(
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            )
        _s3_client = boto3.client("s3", **client_kwargs)
    return _s3_client


def _validate_object_key(key: str) -> str:
    path = PurePosixPath(key)
    if (
        not key
        or path.is_absolute()
        or ".." in path.parts
        or len(path.parts) != 2
        or path.parts[0] != PHOTO_KEY_PREFIX.rstrip("/")
    ):
        raise PhotoNotFoundError("Invalid S3 photo object key.")
    return key


def save_image(
    contents: bytes,
    filename: str,
    content_type: str = "image/jpeg",
) -> Dict[str, Any]:
    """Store an image in private S3 and return its object key and metadata."""
    if not filename or PurePosixPath(filename).name != filename:
        raise StorageError("Invalid destination filename.")
    key = _validate_object_key(f"{PHOTO_KEY_PREFIX}{filename}")

    try:
        get_s3_client().put_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=key,
            Body=contents,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )
    except Exception as exc:
        logger.error("S3 upload failed for key %s: %s", key, exc)
        raise StorageError("Failed to store photo in S3 storage.") from exc

    return {
        "filename": filename,
        "storage_reference": key,
        "storage_type": "s3",
        "size_bytes": len(contents),
        "content_type": content_type,
    }


def read_image(storage_reference: str, storage_type: str) -> bytes:
    """Read only S3-backed photos; legacy local files must be migrated explicitly."""
    if storage_type != "s3":
        raise StorageError(
            "This historical photo is not in S3 and must be migrated before retrieval."
        )
    key = _validate_object_key(storage_reference)
    try:
        response = get_s3_client().get_object(Bucket=settings.S3_BUCKET_NAME, Key=key)
        return response["Body"].read()
    except Exception as exc:
        error_code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if error_code in ("NoSuchKey", "404", "NotFound"):
            raise PhotoNotFoundError("Photo object not found in S3.") from exc
        logger.error("S3 read failed for key %s: %s", key, exc)
        raise StorageError("Failed to retrieve photo from S3 storage.") from exc


def delete_image(storage_reference: str, storage_type: str) -> None:
    """Remove an S3 upload if database registration fails."""
    if storage_type != "s3":
        return
    key = _validate_object_key(storage_reference)
    try:
        get_s3_client().delete_object(Bucket=settings.S3_BUCKET_NAME, Key=key)
    except Exception as exc:
        logger.warning("S3 cleanup failed for %s: %s", key, exc)


def get_viewable_url(storage_reference: str, expiration_seconds: int = 300) -> str:
    """Generate a short-lived URL for a private object after application authorization."""
    key = _validate_object_key(storage_reference)
    try:
        return get_s3_client().generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": key,
                "ResponseCacheControl": "private, no-store",
            },
            ExpiresIn=expiration_seconds,
        )
    except Exception as exc:
        logger.error("Failed to generate S3 presigned URL for %s: %s", key, exc)
        raise StorageError("Failed to generate S3 presigned URL.") from exc
