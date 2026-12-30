"""Vercel Blob ingestion service — downloads PDFs and tracks them in SQLite."""
from __future__ import annotations

import os
import requests
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy.orm import Session
from core.config import settings

load_dotenv()

from database.models import RawPDF
from database.crud import (
    create_raw_pdf,
    get_raw_pdf_by_url,
    update_raw_pdf_status,
)


BLOB_READ_WRITE_TOKEN = settings.blob_read_write_token
VERCEL_BLOB_URL = settings.vercel_blob_url

LOCAL_PDF_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "pdfs")


def ensure_local_dir():
    os.makedirs(LOCAL_PDF_DIR, exist_ok=True)


def download_from_blob(db: Session, source_url: str | None = None, file_name: str | None = None):
    """
    Download a PDF from Vercel Blob and track it in SQLite.
    Returns the RawPDF record.
    """
    url = source_url or VERCEL_BLOB_URL
    if not url:
        raise ValueError("No Vercel Blob URL provided (set VERCEL_BLOB_URL or pass source_url)")

    if not BLOB_READ_WRITE_TOKEN:
        raise ValueError("BLOB_READ_WRITE_TOKEN environment variable not set")

    # Idempotency: skip if already downloaded
    existing = get_raw_pdf_by_url(db, url)
    if existing and existing.status == "downloaded":
        return existing

    # Create or update tracking record
    if existing:
        db_pdf = existing
    else:
        display_name = file_name or os.path.basename(url) or "document.pdf"
        db_pdf = create_raw_pdf(session=db, source_url=url, file_name=display_name)

    # Mark as pending
    db_pdf = update_raw_pdf_status(session=db, db_pdf=db_pdf, status="pending")

    ensure_local_dir()
    local_path = os.path.join(LOCAL_PDF_DIR, db_pdf.file_name)

    # Remove existing file if present to avoid permission/lock errors
    if os.path.exists(local_path):
        try:
            os.remove(local_path)
        except PermissionError:
            # File is locked by another process — use a unique suffix
            import time
            base, ext = os.path.splitext(db_pdf.file_name)
            local_path = os.path.join(LOCAL_PDF_DIR, f"{base}_{int(time.time())}{ext}")
            db_pdf.local_path = local_path

    try:
        headers = {"Authorization": f"Bearer {BLOB_READ_WRITE_TOKEN}"}
        response = requests.get(url, headers=headers, stream=True, timeout=120)
        response.raise_for_status()

        with open(local_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

        file_size = os.path.getsize(local_path)
        db_pdf = update_raw_pdf_status(
            session=db,
            db_pdf=db_pdf,
            status="downloaded",
            local_path=local_path,
        )
        db_pdf.file_size = file_size
        db.commit()
        db.refresh(db_pdf)
        return db_pdf

    except Exception as exc:
        db_pdf = update_raw_pdf_status(
            session=db,
            db_pdf=db_pdf,
            status="failed",
            error_message=str(exc),
        )
        raise