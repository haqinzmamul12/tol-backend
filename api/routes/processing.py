"""Processing API routes — Unstructured parsing + SQLite storage."""
from __future__ import annotations

import os
import json
import logging
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session
from datetime import datetime

from database.crud import (
    get_raw_pdf_by_url,
    get_raw_pdf_by_id,
    update_raw_pdf_status,
    create_raw_pdf_page,
    get_pages_by_raw_pdf,
    get_pages_with_elements,
    delete_pages_by_raw_pdf,
    delete_pdf_markdown_by_raw_pdf,
    create_pdf_markdown,
    get_pdf_markdown_by_raw_pdf,
)
from database.models import get_db, RawPDF
from services.docling_parser import unstructured_parser
from services.markdown_reconstructor import markdown_reconstructor, convert_extraction_to_markdown


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ingest", tags=["ingestion"])


def _compute_pdf_status(page_statuses: list[str]) -> str:
    """Compute overall PDF status from per-page statuses."""
    if not page_statuses:
        return "failed"
    if all(s == "corrupted" for s in page_statuses):
        return "failed"
    if any(s == "corrupted" for s in page_statuses):
        return "partially_processed"
    return "completed"


@router.post("/{pdf_id}/process", status_code=status.HTTP_202_ACCEPTED)
def process_pdf(pdf_id: str, db: Session = Depends(get_db)):
    """
    Parse a downloaded PDF with Unstructured.io and store raw extraction.

    The whole PDF is sent to Unstructured.io. Each page is classified as
    success/blank/error. Raw elements and page tracking are stored.
    No chunking is performed yet — chunking will be done from markdown later.
    """
    # Get the raw PDF record
    db_pdf = db.query(RawPDF).filter(RawPDF.id == pdf_id).first()
    if not db_pdf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF not found")

    # if db_pdf.status != "downloaded":
    #     raise HTTPException(
    #         status_code=status.HTTP_400_BAD_REQUEST,
    #         detail=f"PDF not in 'downloaded' status (current: {db_pdf.status})",
    #     )

    if not db_pdf.local_path or not os.path.exists(db_pdf.local_path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PDF local file not found",
        )

    # Clear any previous processing data (idempotent re-processing)
    delete_pages_by_raw_pdf(session=db, raw_pdf_id=pdf_id)
    delete_pdf_markdown_by_raw_pdf(session=db, raw_pdf_id=pdf_id)

    # Parse with Unstructured.io (whole PDF, page-resilient)
    try:
        page_results = unstructured_parser.parse_pdf(db_pdf.local_path)
    except Exception as exc:
        logger.error(f"Unstructured parse failed for pdf {pdf_id}: {exc}")
        db_pdf = update_raw_pdf_status(
            session=db, db_pdf=db_pdf, status="failed", error_message=str(exc)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Docling parsing failed: {str(exc)}",
        )

    # Process each page — save raw extraction only (no chunking yet)
    ok_pages = 0

    for page_result in page_results:
        # Create page tracking record with serialized elements
        create_raw_pdf_page(
            session=db,
            raw_pdf_id=pdf_id,
            page_number=page_result.page_number,
            page_status=page_result.page_status,
            char_count=page_result.char_count,
            error_message=page_result.error_message,
            elements_json=json.dumps(page_result.elements or []),
        )

        if page_result.page_status == "success" and page_result.text_content:
            ok_pages += 1

    # Compute and set overall PDF status
    page_statuses = [p.page_status for p in page_results]
    pdf_status = _compute_pdf_status(page_statuses)

    db_pdf = update_raw_pdf_status(
        session=db,
        db_pdf=db_pdf,
        status=pdf_status,
    )

    # Build a mapping from page_number to raw elements for markdown reconstruction
    page_elements_by_number: dict[int, list[dict[str, Any]]] = {}
    for p in page_results:
        page_elements_by_number[p.page_number] = p.elements or []

    return {
        "pdf_id": pdf_id,
        "file_name": db_pdf.file_name,
        "status": pdf_status,
        "total_pages": len(page_results),
        "pages": [
            {
                "page_number": p.page_number,
                "page_status": p.page_status,
                "char_count": p.char_count,
                "error_message": p.error_message,
                "text_content": (p.text_content[:2000] + "..." if p.text_content and len(p.text_content) > 2000 else p.text_content),
                "markdown": markdown_reconstructor.page_to_markdown(
                    {
                        "page_number": p.page_number,
                        "elements": [
                            {
                                "type": e.get("type", "unknown"),
                                "text": e.get("text", ""),
                                "table_markdown": e.get("table_markdown"),
                                "key_value_pairs": e.get("key_value_pairs", []),
                                "table_data": e.get("table_data", {}),
                                "coordinates": e.get("coordinates"),
                            }
                            for e in (page_elements_by_number.get(p.page_number, []))
                        ],
                    }
                ) if p.page_status == "success" else None,
            }
            for p in page_results
        ],
        "markdown": markdown_reconstructor.reconstruct(
            [
                {
                    "page_number": p.page_number,
                    "elements": [
                        {
                            "type": e.get("type", "unknown"),
                            "text": e.get("text", ""),
                            "table_markdown": e.get("table_markdown"),
                            "key_value_pairs": e.get("key_value_pairs", []),
                            "table_data": e.get("table_data", {}),
                            "coordinates": e.get("coordinates"),
                        }
                        for e in (page_elements_by_number.get(p.page_number, []))
                    ],
                }
                for p in page_results
                if p.page_status == "success"
            ]
        ),
    }


@router.get("/{pdf_id}/markdown", status_code=status.HTTP_200_OK)
def get_pdf_markdown(pdf_id: str, db: Session = Depends(get_db)):
    """
    Parse a downloaded PDF with Unstructured.io, build production-grade markdown,
    and save it to SQLite. Clears any previous markdown for this PDF on rerun.
    """
    db_pdf = db.query(RawPDF).filter(RawPDF.id == pdf_id).first()
    if not db_pdf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF not found")

    if not db_pdf.local_path or not os.path.exists(db_pdf.local_path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PDF local file not found",
        )

    # Fetch saved raw elements from SQLite (no Unstructured.io call)
    db_pages = get_pages_with_elements(session=db, raw_pdf_id=pdf_id)

    # Convert stored elements back to page dicts for markdown reconstruction
    pages_for_md = []
    ok_pages = 0
    for db_page in db_pages:
        try:
            elements = json.loads(db_page.elements_json) if db_page.elements_json else []
        except (json.JSONDecodeError, TypeError):
            elements = []

        if db_page.page_status == "success":
            ok_pages += 1

        pages_for_md.append({
            "page_number": db_page.page_number,
            "page_status": db_page.page_status,
            "elements": elements,
        })

    # Build extraction dict and use user's convert_extraction_to_markdown
    extraction = {
        "pdf_id": pdf_id,
        "file_name": db_pdf.file_name,
        "total_pages": ok_pages,
        "pages": pages_for_md,
    }

    markdown = convert_extraction_to_markdown(extraction)

    # Clear previous markdown for this PDF (clear-on-rerun)
    delete_pdf_markdown_by_raw_pdf(session=db, raw_pdf_id=pdf_id)

    # Save new markdown to SQLite
    char_count = len(markdown)
    create_pdf_markdown(
        session=db,
        raw_pdf_id=pdf_id,
        markdown=markdown,
        total_pages=ok_pages,
        char_count=char_count,
    )

    # Save .md file to disk for optional download
    base_name = os.path.splitext(db_pdf.file_name)[0]
    md_filename = f"{base_name}.md"
    md_path = os.path.join("data", "markdowns", md_filename)
    os.makedirs(os.path.dirname(md_path), exist_ok=True)
    with open(md_path, "w", encoding="utf-8") as md_file:
        md_file.write(markdown)

    return PlainTextResponse(
        content=markdown,
        media_type="text/markdown",
    )


@router.get("/{pdf_id}/pages")
def get_pdf_pages(pdf_id: str, db: Session = Depends(get_db)):
    """Get per-page parsing status for a PDF."""
    db_pdf = db.query(RawPDF).filter(RawPDF.id == pdf_id).first()
    if not db_pdf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF not found")

    pages = get_pages_by_raw_pdf(session=db, raw_pdf_id=pdf_id)
    return {
        "pdf_id": pdf_id,
        "file_name": db_pdf.file_name,
        "pages": [
            {
                "id": p.id,
                "page_number": p.page_number,
                "page_status": p.page_status,
                "char_count": p.char_count,
                "error_message": p.error_message,
                "processed_at": p.processed_at.isoformat() if p.processed_at else None,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in pages
        ],
    }

