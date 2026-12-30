
"""
Unstructured.io PDF parsing service.

Features:
- Whole-document PDF parsing
- Scanned forms and key-value extraction
- Table HTML extraction and reconstruction
- BeautifulSoup-based table parsing
- Structured JSON table rows
- Table Markdown representation
- Layout element types and reading order
- Coordinates and bounding boxes
- Complete metadata preservation

Uses Unstructured.io TransformClient API.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, asdict, is_dataclass
from pathlib import Path
from typing import Any, Optional, Mapping

from bs4 import BeautifulSoup

from core.config import settings

logger = logging.getLogger(__name__)


# =========================================================
# PAGE RESULT
# =========================================================

@dataclass
class PageResult:
    """Structured result for a single PDF page."""

    page_number: int
    page_status: str
    char_count: int
    text_content: str
    error_message: Optional[str] = None
    elements: list[dict[str, Any]] = field(default_factory=list)


# =========================================================
# UNSTRUCTURED PARSER
# =========================================================

class UnstructuredParser:
    """Parse PDFs using Unstructured.io TransformClient."""

    def __init__(self):
        self._client = None

    # -----------------------------------------------------
    # CLIENT INITIALIZATION
    # -----------------------------------------------------

    def _get_client(self):

        if self._client is not None:
            return self._client

        try:
            from unstructured_transform_client import TransformClient

        except ImportError as exc:
            raise ImportError(
                "unstructured-transform-client is not installed. "
                "Run: pip install unstructured-transform-client"
            ) from exc

        api_key = settings.unstructured_api_key

        api_url = (
            settings.unstructured_api_url
            or "https://transform.unstructured.io"
        )

        if not api_key:
            raise ValueError(
                "UNSTRUCTURED_API_KEY is not configured."
            )

        self._client = TransformClient(
            api_key=api_key,
            server_url=api_url,
        )

        logger.info(
            "Unstructured.io client initialized: %s",
            api_url,
        )

        return self._client

    # -----------------------------------------------------
    # OBJECT SERIALIZATION
    # -----------------------------------------------------

    @classmethod
    def _to_plain(cls, value: Any) -> Any:
        """Convert SDK objects into JSON-compatible values."""

        if value is None:
            return None

        if isinstance(value, (str, int, float, bool)):
            return value

        if isinstance(value, Mapping):
            return {
                str(key): cls._to_plain(val)
                for key, val in value.items()
            }

        if isinstance(value, (list, tuple, set)):
            return [
                cls._to_plain(item)
                for item in value
            ]

        if is_dataclass(value):
            return cls._to_plain(asdict(value))

        if hasattr(value, "model_dump"):
            try:
                return cls._to_plain(
                    value.model_dump(mode="json")
                )
            except Exception:
                pass

        if hasattr(value, "dict"):
            try:
                return cls._to_plain(value.dict())
            except Exception:
                pass

        if hasattr(value, "to_dict"):
            try:
                return cls._to_plain(value.to_dict())
            except Exception:
                pass

        if hasattr(value, "__dict__"):
            try:
                return cls._to_plain({
                    key: val
                    for key, val in vars(value).items()
                    if not key.startswith("_")
                })
            except Exception:
                pass

        return str(value)

    @staticmethod
    def _get_attribute(obj: Any, name: str, default=None):
        """Read values from dictionaries or SDK objects."""

        if isinstance(obj, Mapping):
            return obj.get(name, default)

        return getattr(obj, name, default)

    # -----------------------------------------------------
    # HTML TABLE EXTRACTION
    # -----------------------------------------------------

    @staticmethod
    def _clean_cell(cell) -> str:
        """Extract clean text from an HTML table cell."""

        return cell.get_text(" ", strip=True)

    @classmethod
    def _parse_table_html(
        cls,
        table_html: Optional[str],
        element_type: str,
    ) -> dict[str, Any]:
        """
        Reconstruct table HTML into structured data.

        Supports:
        - Normal tables
        - Tables with th/td headers
        - Form HTML with Key/Value columns
        - Key-value pair extraction
        - Markdown table generation

        Original HTML is preserved separately.
        """

        if not table_html:
            return {
                "headers": [],
                "rows": [],
                "key_value_pairs": [],
                "markdown": None,
            }

        soup = BeautifulSoup(table_html, "html.parser")

        table = soup.find("table")

        if table is None:
            logger.warning(
                "HTML was returned but no table element was found."
            )

            return {
                "headers": [],
                "rows": [],
                "key_value_pairs": [],
                "markdown": None,
            }

        html_rows = table.find_all("tr")

        if not html_rows:
            return {
                "headers": [],
                "rows": [],
                "key_value_pairs": [],
                "markdown": None,
            }

        parsed_rows = []

        for row in html_rows:

            cells = row.find_all(
                ["th", "td"],
                recursive=False,
            )

            values = [
                cls._clean_cell(cell)
                for cell in cells
            ]

            if values:
                parsed_rows.append({
                    "values": values,
                    "has_header": any(
                        cell.name == "th"
                        for cell in cells
                    ),
                })

        if not parsed_rows:
            return {
                "headers": [],
                "rows": [],
                "key_value_pairs": [],
                "markdown": None,
            }

        # Use the first row as headers when it contains
        # <th> elements or when it is the first table row.
        headers = parsed_rows[0]["values"]

        data_rows = parsed_rows[1:]

        # Normalize empty or duplicate column names.
        normalized_headers = []
        used_headers = {}

        for index, header in enumerate(headers):

            header = header.strip() or f"column_{index + 1}"

            used_headers[header] = used_headers.get(header, 0) + 1

            if used_headers[header] > 1:
                header = (
                    f"{header}_{used_headers[header]}"
                )

            normalized_headers.append(header)

        # Build structured rows.
        structured_rows = []

        for row in data_rows:

            values = row["values"]

            structured_row = {}

            for index, header in enumerate(normalized_headers):

                structured_row[header] = (
                    values[index]
                    if index < len(values)
                    else ""
                )

            structured_rows.append(structured_row)

        # Detect forms using element type or column names.
        normalized_type = element_type.lower()

        header_names = [
            header.strip().lower()
            for header in normalized_headers
        ]

        is_form = (
            normalized_type == "form"
            or (
                len(header_names) >= 2
                and header_names[0] == "key"
                and header_names[1] == "value"
            )
        )

        key_value_pairs = []

        if is_form and len(normalized_headers) >= 2:

            key_column = normalized_headers[0]
            value_column = normalized_headers[1]

            for row in structured_rows:

                key = row.get(key_column, "")
                value = row.get(value_column, "")

                if key:
                    key_value_pairs.append({
                        "key": key,
                        "value": value,
                    })

        # Generate Markdown without discarding HTML.
        markdown_lines = []

        markdown_lines.append(
            "| " + " | ".join(normalized_headers) + " |"
        )

        markdown_lines.append(
            "| " + " | ".join(
                ["---"] * len(normalized_headers)
            ) + " |"
        )

        for row in structured_rows:

            values = [
                str(row.get(header, ""))
                .replace("|", "\\|")
                .replace("\n", " ")
                for header in normalized_headers
            ]

            markdown_lines.append(
                "| " + " | ".join(values) + " |"
            )

        return {
            "headers": normalized_headers,
            "rows": structured_rows,
            "key_value_pairs": key_value_pairs,
            "is_form": is_form,
            "markdown": "\n".join(markdown_lines),
        }

    # -----------------------------------------------------
    # ELEMENT SERIALIZATION
    # -----------------------------------------------------

    @classmethod
    def _serialize_element(cls, element: Any) -> dict[str, Any]:
        """
        Preserve the complete element and extract
        structured table/form representations.
        """

        raw_element = cls._to_plain(element)

        if not isinstance(raw_element, dict):
            raw_element = {
                "raw_element": raw_element
            }

        metadata = cls._get_attribute(
            element,
            "metadata",
            {},
        )

        metadata_plain = cls._to_plain(metadata)

        if not isinstance(metadata_plain, dict):
            metadata_plain = {}

        element_text = (
            cls._get_attribute(element, "text", "")
            or ""
        )

        element_type = (
            cls._get_attribute(element, "type")
            or cls._get_attribute(element, "category")
            or "unknown"
        )

        element_type = str(element_type)

        element_id = cls._get_attribute(
            element,
            "element_id",
        )

        # IMPORTANT:
        # Unstructured.io returns HTML through
        # metadata.text_as_html.
        table_html = (
            cls._get_attribute(metadata, "text_as_html")
            or metadata_plain.get("text_as_html")
            or cls._get_attribute(element, "table_html")
            or cls._get_attribute(metadata, "table_html")
            or metadata_plain.get("table_html")
        )

        coordinates = (
            cls._get_attribute(metadata, "coordinates")
            or cls._get_attribute(element, "coordinates")
            or metadata_plain.get("coordinates")
        )

        # Parse HTML only when available.
        table_data = cls._parse_table_html(
            table_html=table_html,
            element_type=element_type,
        )

        return {
            "type": element_type,
            "element_id": (
                str(element_id)
                if element_id
                else None
            ),
            "text": str(element_text),

            # Original HTML.
            "table_html": table_html,

            # Reconstructed structure.
            "table_data": table_data,

            # Direct access to form fields.
            "key_value_pairs": table_data.get(
                "key_value_pairs",
                [],
            ),

            # Table representation for RAG.
            "table_markdown": table_data.get("markdown"),

            # Layout information.
            "coordinates": cls._to_plain(coordinates),

            # Complete original metadata.
            "metadata": metadata_plain,

            # Complete serialized SDK element.
            "raw_element": raw_element,
        }

    # -----------------------------------------------------
    # PDF PARSING
    # -----------------------------------------------------

    def parse_pdf(self, file_path: str) -> list[PageResult]:

        pdf_path = Path(file_path)

        if not pdf_path.exists():
            raise FileNotFoundError(
                f"PDF not found: {pdf_path}"
            )

        if pdf_path.suffix.lower() != ".pdf":
            raise ValueError(
                f"Expected PDF file: {pdf_path}"
            )

        logger.info(
            "Starting Unstructured.io parsing: %s",
            pdf_path.name,
        )

        client = self._get_client()

        # -------------------------------------------------
        # WHOLE DOCUMENT API CALL
        # -------------------------------------------------

        try:
            with open(pdf_path, "rb") as pdf_file:

                result = client.parse.run(
                    input=pdf_file,
                    output="elements",
                    profile="best",
                    include=[
                        "coordinates",
                        "table_html",
                    ],
                )

            logger.info(
                "Unstructured.io parsing completed."
            )

        except Exception as exc:

            logger.exception(
                "Unstructured.io parsing failed: %s",
                exc,
            )

            return [
                PageResult(
                    page_number=1,
                    page_status="error",
                    char_count=0,
                    text_content="",
                    error_message=str(exc),
                )
            ]

        # -------------------------------------------------
        # EXTRACT ELEMENTS
        # -------------------------------------------------

        all_elements = (
            self._get_attribute(result, "elements", [])
            or []
        )

        logger.info(
            "Total elements received: %d",
            len(all_elements),
        )

        elements_by_page: dict[
            int,
            list[dict[str, Any]]
        ] = {}

        for element in all_elements:

            metadata = self._get_attribute(
                element,
                "metadata",
                {},
            )

            page_number = (
                self._get_attribute(
                    metadata,
                    "page_number",
                    1,
                )
                or 1
            )

            try:
                page_number = int(page_number)
            except (TypeError, ValueError):
                page_number = 1

            serialized = self._serialize_element(element)

            elements_by_page.setdefault(
                page_number,
                [],
            ).append(serialized)

        if not elements_by_page:

            logger.warning(
                "No elements returned for PDF: %s",
                pdf_path.name,
            )

            return [
                PageResult(
                    page_number=1,
                    page_status="empty",
                    char_count=0,
                    text_content="",
                    elements=[],
                )
            ]

        # -------------------------------------------------
        # BUILD PAGE RESULTS
        # -------------------------------------------------

        page_results = []

        page_numbers = sorted(elements_by_page.keys())

        logger.info(
            "Pages containing elements: %d",
            len(page_numbers),
        )

        for page_number in page_numbers:

            page_elements = elements_by_page[page_number]

            text_parts = []

            for element in page_elements:

                element_text = element.get("text", "")

                # For tables/forms, use reconstructed
                # Markdown so headers remain associated
                # with their corresponding values.
                table_markdown = element.get(
                    "table_markdown"
                )

                if table_markdown:
                    content = table_markdown

                else:
                    content = element_text

                if content:
                    text_parts.append(content)

            page_text = "\n\n".join(text_parts).strip()

            page_results.append(
                PageResult(
                    page_number=page_number,
                    page_status=(
                        "success" if page_text else "empty"
                    ),
                    char_count=len(page_text),
                    text_content=page_text,
                    error_message=None,
                    elements=page_elements,
                )
            )

            table_count = sum(
                1
                for element in page_elements
                if element.get("table_html")
            )

            form_count = sum(
                1
                for element in page_elements
                if element.get("table_data", {}).get("is_form")
            )

            logger.info(
                "Page %d | Elements: %d | Tables: %d | "
                "Forms: %d | Characters: %d",
                page_number,
                len(page_elements),
                table_count,
                form_count,
                len(page_text),
            )

        # -------------------------------------------------
        # FINAL SUMMARY
        # -------------------------------------------------

        successful = sum(
            p.page_status == "success"
            for p in page_results
        )

        empty = sum(
            p.page_status == "empty"
            for p in page_results
        )

        failed = sum(
            p.page_status == "error"
            for p in page_results
        )

        total_tables = sum(
            1
            for page in page_results
            for element in page.elements
            if element.get("table_html")
        )

        total_forms = sum(
            1
            for page in page_results
            for element in page.elements
            if element.get("table_data", {}).get("is_form")
        )

        logger.info(
            "PDF parsing summary | Pages: %d | Success: %d | "
            "Empty: %d | Failed: %d | Elements: %d | "
            "Tables: %d | Forms: %d",
            len(page_results),
            successful,
            empty,
            failed,
            len(all_elements),
            total_tables,
            total_forms,
        )

        return page_results


# =========================================================
# SHARED PARSER INSTANCE
# =========================================================

unstructured_parser = UnstructuredParser()
