"""Ingestion API routes — Vercel Blob PDF download tracking."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database.crud import list_raw_pdfs
from database.models import get_db
from services.blob_ingestion import download_from_blob
from core.config import settings


router = APIRouter(prefix="/ingest", tags=["ingestion"])


@router.post("/blob", status_code=status.HTTP_202_ACCEPTED)
def ingest_blob(source_url: str | None = None, db: Session = Depends(get_db)):
    """Trigger download of a PDF from Vercel Blob."""
    try:
        record = download_from_blob(db=db, source_url=source_url)
        return {
            "id": record.id,
            "file_name": record.file_name,
            "status": record.status,
            "local_path": record.local_path,
            "downloaded_at": record.downloaded_at.isoformat() if record.downloaded_at else None,
        }
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


@router.get("/status")
def ingestion_status(db: Session = Depends(get_db)):
    """List all tracked raw PDFs and their download status."""
    records = list_raw_pdfs(db)
    return [
        {
            "id": r.id,
            "source_url": r.source_url,
            "file_name": r.file_name,
            "file_size": r.file_size,
            "status": r.status,
            "local_path": r.local_path,
            "downloaded_at": r.downloaded_at.isoformat() if r.downloaded_at else None,
            "error_message": r.error_message,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in records
    ]