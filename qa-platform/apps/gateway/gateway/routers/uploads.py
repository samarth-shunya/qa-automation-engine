"""Upload routes — presigned PUT so the gateway never touches APK bytes."""

from __future__ import annotations

import os
import tempfile
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from qa_core.storage import download_to, presign_put, upload_bytes
from qa_db import AppUpload, TestCaseUpload, session_scope
from qa_shared import (
    CreateUploadRequest,
    CreateUploadResponse,
    ParsePreview,
    TestCaseUploadResponse,
    UploadMeta,
)

from gateway.preview import preview_bytes

router = APIRouter(prefix="/uploads", tags=["uploads"])

_APK_CONTENT_TYPE = "application/vnd.android.package-archive"


@router.post("", response_model=CreateUploadResponse)
def create_upload(body: CreateUploadRequest) -> CreateUploadResponse:
    if not body.filename.lower().endswith(".apk"):
        raise HTTPException(status_code=400, detail="Only .apk files are accepted")

    upload_id = uuid4()
    key = f"apks/{upload_id}.apk"
    put_url = presign_put(key, _APK_CONTENT_TYPE)

    with session_scope() as session:
        session.add(AppUpload(id=upload_id, apk_key=key))

    return CreateUploadResponse(upload_id=upload_id, put_url=put_url)


@router.get("/{upload_id}/meta", response_model=UploadMeta)
def get_upload_meta(upload_id: UUID) -> UploadMeta:
    with session_scope() as session:
        upload = session.get(AppUpload, upload_id)
        if upload is None:
            raise HTTPException(status_code=404, detail="Upload not found")
        return UploadMeta(
            upload_id=upload.id,
            package_name=upload.package_name,
            version_name=upload.version_name,
            version_code=upload.version_code,
        )


_TC_ACCEPTED_EXTENSIONS = {
    ".feature", ".yaml", ".yml", ".json", ".csv",
    ".xlsx", ".xls", ".txt", ".md",
}
_TC_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


@router.post("/test-cases", response_model=TestCaseUploadResponse)
async def create_test_case_upload(
    file: Annotated[UploadFile, File()],
) -> TestCaseUploadResponse:
    filename = file.filename or "upload"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _TC_ACCEPTED_EXTENSIONS:
        accepted = ", ".join(sorted(_TC_ACCEPTED_EXTENSIONS))
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Accepted: {accepted}",
        )

    raw = await file.read()
    if len(raw) > _TC_MAX_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 10 MB limit")

    fmt = _ext_to_format(ext)
    upload_id = uuid4()
    key = f"test-case-uploads/{upload_id}{ext}"

    upload_bytes(raw, key, file.content_type or "application/octet-stream")

    with session_scope() as session:
        session.add(
            TestCaseUpload(
                id=upload_id,
                upload_key=key,
                filename=filename,
                format=fmt,
                file_size_bytes=len(raw),
            )
        )

    return TestCaseUploadResponse(
        test_case_upload_id=upload_id,
        filename=filename,
        format=fmt,
    )


@router.get("/test-cases/{upload_id}/preview", response_model=ParsePreview)
def get_test_case_preview(upload_id: UUID) -> ParsePreview:
    with session_scope() as session:
        tc_upload = session.get(TestCaseUpload, upload_id)
        if tc_upload is None:
            raise HTTPException(status_code=404, detail="Test case upload not found")
        key = tc_upload.upload_key
        filename = tc_upload.filename
        fmt = tc_upload.format
        file_size = tc_upload.file_size_bytes

    # Download from object storage (≤10 MB, synchronous is fine)
    with tempfile.NamedTemporaryFile(delete=False) as f:
        tmp_path = f.name
    try:
        download_to(key, tmp_path)
        with open(tmp_path, "rb") as f:
            raw = f.read()
    finally:
        os.unlink(tmp_path)  # os imported at module top

    info = preview_bytes(filename, raw)
    count = info["test_case_count"]
    est_min = max(1, round(count * 8 * 6 / 60))   # avg 8 steps × 6s per step

    return ParsePreview(
        test_case_upload_id=upload_id,
        filename=filename,
        format=fmt,
        file_size_bytes=file_size,
        test_case_count=count,
        suite_names=info["suite_names"],
        sample_titles=info["sample_titles"],
        warnings=info["warnings"],
        estimated_runtime_min=est_min,
    )


def _ext_to_format(ext: str) -> str:
    return {
        ".feature": "gherkin",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".json": "json",
        ".csv": "csv",
        ".xlsx": "excel",
        ".xls": "excel",
        ".txt": "natural_language",
        ".md": "natural_language",
    }.get(ext, "unknown")
