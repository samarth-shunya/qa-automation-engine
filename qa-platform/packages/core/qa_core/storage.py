"""Object storage helper (S3-compatible: MinIO local, GCS/S3 prod).

The gateway NEVER proxies APK bytes — it hands the browser a presigned PUT URL
and the browser uploads directly. Everything heavy is artifact-by-reference.
"""

from __future__ import annotations

import boto3
from botocore.client import Config

from qa_core.settings import get_settings


def _client():
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint_url,
        region_name=s.s3_region,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        config=Config(signature_version="s3v4"),
    )


def _presign_client():
    """Boto3 client whose endpoint is the public-facing URL.

    generate_presigned_url() is pure crypto — no network call — so it is safe
    to use the browser-reachable host here even when running inside Docker.
    The resulting URL will have the correct host baked into its HMAC signature,
    which means the browser (or server-side proxy) can PUT directly without a
    signature mismatch.
    """
    s = get_settings()
    endpoint = s.s3_public_url or s.s3_endpoint_url
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=s.s3_region,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        config=Config(signature_version="s3v4"),
    )


def ensure_bucket() -> None:
    s = get_settings()
    client = _client()
    existing = {b["Name"] for b in client.list_buckets().get("Buckets", [])}
    if s.s3_bucket not in existing:
        client.create_bucket(Bucket=s.s3_bucket)


def configure_bucket_cors() -> None:
    """Set permissive CORS on the bucket so browsers can PUT/GET presigned URLs."""
    s = get_settings()
    _client().put_bucket_cors(
        Bucket=s.s3_bucket,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": ["*"],
                    "AllowedMethods": ["GET", "PUT", "POST", "DELETE", "HEAD"],
                    "AllowedHeaders": ["*"],
                    "ExposeHeaders": ["ETag"],
                    "MaxAgeSeconds": 3600,
                }
            ]
        },
    )


def presign_put(key: str, content_type: str) -> str:
    s = get_settings()
    return _presign_client().generate_presigned_url(
        "put_object",
        Params={"Bucket": s.s3_bucket, "Key": key, "ContentType": content_type},
        ExpiresIn=s.s3_presign_ttl_seconds,
    )


def presign_get(key: str) -> str:
    s = get_settings()
    return _presign_client().generate_presigned_url(
        "get_object",
        Params={"Bucket": s.s3_bucket, "Key": key},
        ExpiresIn=s.s3_presign_ttl_seconds,
    )


def download_to(key: str, dest_path: str) -> None:
    s = get_settings()
    _client().download_file(s.s3_bucket, key, dest_path)


def upload_file(src_path: str, key: str, content_type: str | None = None) -> str:
    s = get_settings()
    extra = {"ContentType": content_type} if content_type else None
    _client().upload_file(src_path, s.s3_bucket, key, ExtraArgs=extra)
    return key


def upload_bytes(data: bytes, key: str, content_type: str | None = None) -> str:
    s = get_settings()
    kwargs = {"Bucket": s.s3_bucket, "Key": key, "Body": data}
    if content_type:
        kwargs["ContentType"] = content_type
    _client().put_object(**kwargs)
    return key
