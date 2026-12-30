
"""Convert Unstructured PDF extraction JSON into structure-aware Markdown.

Features:
- Document, page, and block markers
- Persistent heading hierarchy across pages
- Heading-level provenance and confidence
- Structured table and form reconstruction
- HTML rowspan/colspan handling
- Aligned Markdown tables without truncating cell text
- Lists, warnings, notes, and ordinary text
- Stable block, table, and element references
- Markdown fallback for pages without structured elements
- Reading-order preservation
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup


# =========================================================
# Configuration
# =========================================================

DOCUMENT_FOOTER_PATTERN = re.compile(
    r"OPENREACH-STYLE FTTO / FTTC ORDER OPERATIONS"
    r"\s*\|\s*SYNTHETIC PORTFOLIO CORPUS"
    r"\s*Page\s*\d+",
    re.IGNORECASE,
)

PAGE_HEADING_PATTERN = re.compile(
    r"^##\s*Page\s+\d+\s*$",
    re.MULTILINE,
)

WARNING_PATTERN = re.compile(
    r"^\s*(warning|caution|danger|important warning)\s*[:\-]",
    re.IGNORECASE,
)

NOTE_PATTERN = re.compile(
    r"^\s*(note|remark|tip|observation)\s*[:\-]",
    re.IGNORECASE,
)

NUMBERED_SECTION_PATTERN = re.compile(
    r"^\s*\d+(?:\.\d+)*\s*[|.)\-:]\s*\S+"
)


# =========================================================
# General utilities
# =========================================================

def clean_text(value: Any) -> str:
    """Normalize extracted text without removing meaningful content."""

    if value is None:
        return ""

    text = str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\xa0", " ")

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def preserve_markdown_layout(text: str) -> str:
    """Normalize Markdown while preserving table alignment spaces."""

    if not text:
        return ""

    text = str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\xa0", " ")

    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


def markdown_escape(value: Any) -> str:
    """Escape text for safe Markdown table rendering."""

    text = clean_text(value)
    text = text.replace("\\", "\\\\")
    text = text.replace("|", r"\|")
    text = re.sub(r"\s*\n\s*", " ", text)

    return text.strip()


def get_value(data: Any, *keys: str, default=None):
    """Safely retrieve the first available dictionary value."""

    if not isinstance(data, dict):
        return default

    for key in keys:
        if key in data and data[key] is not None:
            return data[key]

    return default


def normalize_label(value: str) -> str:
    return re.sub(r"\s+", " ", clean_text(value)).lower()


def compact_json(data: dict[str, Any]) -> str:
    """Serialize metadata safely inside an HTML comment."""

    return json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("--", "\\u002d\\u002d")


def create_stable_id(*parts: Any) -> str:
    """Create deterministic identifiers from source information."""

    raw = "|".join(
        clean_text(part)
        for part in parts
    )

    digest = hashlib.sha1(
        raw.encode("utf-8")
    ).hexdigest()[:12]

    return f"block_{digest}"


def safe_int(value: Any, default=None):
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


# =========================================================
# Block metadata
# =========================================================

def create_block_metadata(
    *,
    document_id: str,
    page_number: Any,
    block_type: str,
    block_index: int,
    content: str,
    heading_path: list[str],
    element_id: Any = None,
    coordinates: Any = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:

    stable_id = create_stable_id(
        document_id,
        page_number,
        element_id or block_index,
        block_type,
        content,
    )

    metadata = {
        "id": stable_id,
        "type": block_type,
        "document_id": document_id,
        "page": page_number,
        "element_id": element_id,
        "block_index": block_index,
        "heading_path": list(heading_path),
    }

    if coordinates is not None:
        metadata["coordinates"] = coordinates

    if extra:
        metadata.update(extra)

    return metadata


def wrap_block(
    content: str,
    metadata: dict[str, Any],
) -> str:

    if not content.strip():
        return ""

    marker = compact_json(metadata)

    return (
        f"<!-- block-start: {marker} -->\n\n"
        f"{content.strip()}\n\n"
        f"<!-- block-end: {metadata['id']} -->"
    )


# =========================================================
# HTML table extraction
# =========================================================

def extract_html_table(table_html: str) -> dict[str, Any]:
    """
    Extract a table while preserving cell contents.

    Supports:
    - th and td
    - rowspan
    - colspan
    - multiple rows
    - nested cell text

    Note: complex nested tables may require a dedicated
    recursive table parser. This function extracts the
    primary table's row structure.
    """

    soup = BeautifulSoup(
        table_html,
        "html.parser",
    )

    table = soup.find("table")

    if table is None:
        return {
            "headers": [],
            "rows": [],
            "has_header": False,
        }

    extracted_rows = []
    occupied = {}

    for row_index, tr in enumerate(table.find_all("tr")):

        row = []
        column_index = 0

        cells = tr.find_all(
            ["th", "td"],
            recursive=False,
        )

        for cell in cells:

            while (row_index, column_index) in occupied:
                row.append(occupied.pop((row_index, column_index)))
                column_index += 1

            value = clean_text(
                cell.get_text(" ", strip=True)
            )

            colspan = max(
                1,
                safe_int(cell.get("colspan"), 1),
            )

            rowspan = max(
                1,
                safe_int(cell.get("rowspan"), 1),
            )

            row.append(value)

            for offset in range(1, colspan):
                row.append("")

            for future_row in range(
                row_index + 1,
                row_index + rowspan,
            ):
                for offset in range(colspan):
                    occupied[(future_row, column_index + offset)] = ""

            column_index += colspan

        while (row_index, column_index) in occupied:
            row.append(occupied.pop((row_index, column_index)))
            column_index += 1

        if row:
            extracted_rows.append(row)

    if not extracted_rows:
        return {
            "headers": [],
            "rows": [],
            "has_header": False,
        }

    first_row = table.find("tr")

    has_header = (
        first_row is not None
        and first_row.find("th", recursive=False) is not None
    )

    if has_header:
        headers = extracted_rows[0]
        rows = extracted_rows[1:]
    else:
        column_count = max(
            len(row)
            for row in extracted_rows
        )

        headers = [
            f"Column {index + 1}"
            for index in range(column_count)
        ]

        rows = extracted_rows

    # Never discard additional columns silently.
    column_count = max(
        len(headers),
        max((len(row) for row in rows), default=0),
    )

    headers = list(headers)

    while len(headers) < column_count:
        headers.append(
            f"Column {len(headers) + 1}"
        )

    normalized_rows = []

    for row in rows:

        normalized = list(row)

        while len(normalized) < column_count:
            normalized.append("")

        normalized_rows.append(normalized)

    return {
        "headers": headers,
        "rows": normalized_rows,
        "has_header": has_header,
    }


# =========================================================
# Structured table data
# =========================================================

def normalize_table_data(
    table_data: Any,
) -> dict[str, Any]:

    if not isinstance(table_data, dict):
        return {
            "headers": [],
            "rows": [],
            "has_header": False,
        }

    headers = table_data.get("headers") or []
    rows = table_data.get("rows") or []

    normalized_headers = [
        clean_text(header)
        for header in headers
    ]

    normalized_rows = []

    for row in rows:

        if isinstance(row, dict):

            values = [
                clean_text(row.get(header, ""))
                for header in normalized_headers
            ]

        elif isinstance(row, (list, tuple)):

            values = [
                clean_text(value)
                for value in row
            ]

        else:
            continue

        normalized_rows.append(values)

    column_count = max(
        len(normalized_headers),
        max(
            (len(row) for row in normalized_rows),
            default=0,
        ),
    )

    while len(normalized_headers) < column_count:
        normalized_headers.append(
            f"Column {len(normalized_headers) + 1}"
        )

    for row in normalized_rows:

        while len(row) < column_count:
            row.append("")

    return {
        "headers": normalized_headers,
        "rows": normalized_rows,
        "has_header": bool(table_data.get("has_header", True)),
    }


# =========================================================
# Form detection and rendering
# =========================================================

def is_form_table(
    headers: list[str],
    element_type: str = "",
) -> bool:

    if "form" in element_type.lower():
        return True

    normalized = [
        normalize_label(header)
        for header in headers
    ]

    form_header_pairs = {
        ("key", "value"),
        ("field", "value"),
        ("label", "value"),
        ("parameter", "value"),
        ("attribute", "value"),
        ("name", "value"),
        ("field name", "field value"),
    }

    return (
        len(normalized) >= 2
        and tuple(normalized[:2]) in form_header_pairs
    )


def render_form(
    headers: list[str],
    rows: list[list[str]],
) -> str:

    if not rows:
        return ""

    output = [
        "### Form Fields",
        "",
    ]

    for row in rows:

        label = clean_text(row[0]) if len(row) > 0 else ""
        value = clean_text(row[1]) if len(row) > 1 else ""

        if not label and not value:
            continue

        if not label:
            label = "Unlabelled field"

        output.append(
            f"- **{label}:** "
            f"{value if value else 'Not provided'}"
        )

    return "\n".join(output)


# =========================================================
# Markdown table rendering
# =========================================================

def render_markdown_table(
    headers: list[str],
    rows: list[list[str]],
) -> str:

    if not headers:
        return ""

    column_count = len(headers)

    formatted_headers = [
        markdown_escape(header)
        for header in headers
    ]

    formatted_rows = []

    for row in rows:

        values = list(row)

        while len(values) < column_count:
            values.append("")

        # Do not silently discard additional cell values.
        if len(values) > column_count:
            for index in range(column_count, len(values)):
                formatted_headers.append(
                    f"Column {index + 1}"
                )

            column_count = len(formatted_headers)

            for existing_row in formatted_rows:
                while len(existing_row) < column_count:
                    existing_row.append("")

        formatted_rows.append([
            markdown_escape(value)
            for value in values
        ])

    while len(formatted_headers) < column_count:
        formatted_headers.append(
            f"Column {len(formatted_headers) + 1}"
        )

    column_widths = []

    for col_index in range(column_count):

        lengths = [
            len(formatted_headers[col_index])
        ]

        lengths.extend(
            len(row[col_index])
            for row in formatted_rows
        )

        column_widths.append(
            max(3, max(lengths))
        )

    def render_row(values: list[str]) -> str:

        cells = []

        for col_index in range(column_count):

            value = values[col_index]

            cells.append(
                " " + value.ljust(column_widths[col_index]) + " "
            )

        return "|" + "|".join(cells) + "|"

    output = [
        render_row(formatted_headers),
        "|" + "|".join(
            "-" * (width + 2)
            for width in column_widths
        ) + "|",
    ]

    for row in formatted_rows:
        output.append(render_row(row))

    return "\n".join(output)


def render_table(
    table_data: dict[str, Any],
    element_type: str = "",
) -> tuple[str, str]:

    headers = table_data.get("headers", [])
    rows = table_data.get("rows", [])

    if not headers:
        return "", "table"

    if is_form_table(headers, element_type):
        return render_form(headers, rows), "form"

    return render_markdown_table(headers, rows), "table"


# =========================================================
# Element classification
# =========================================================

def classify_text_block(
    text: str,
    element_type: str,
) -> str:

    normalized_type = (
        element_type.lower()
        .replace(" ", "")
        .replace("_", "")
    )

    if normalized_type in {
        "title",
        "header",
        "sectionheader",
        "heading",
    }:
        return "heading"

    if normalized_type in {
        "listitem",
        "list",
        "listentry",
    }:
        return "list"

    if normalized_type in {
        "warning",
        "caution",
        "danger",
    }:
        return "warning"

    if normalized_type in {
        "note",
        "tip",
    }:
        return "note"

    if WARNING_PATTERN.match(text):
        return "warning"

    if NOTE_PATTERN.match(text):
        return "note"

    return "text"


# =========================================================
# Heading hierarchy
# =========================================================

def get_heading_level(
    element_type: str,
    metadata: dict[str, Any],
    text: str = "",
) -> tuple[int, str, str]:
    """
    Return:
        heading level, source, confidence

    Priority:
    1. Explicit heading_level
    2. Unstructured category_depth
    3. Semantic element type
    4. Conservative text-based fallback

    We do not claim inferred levels are source-confirmed.
    """

    explicit_level = get_value(
        metadata,
        "heading_level",
        "level",
    )

    explicit_level = safe_int(explicit_level)

    if explicit_level is not None:
        return (
            max(1, min(6, explicit_level)),
            "explicit_metadata",
            "high",
        )

    category_depth = safe_int(
        metadata.get("category_depth")
    )

    if category_depth is not None:
        return (
            max(2, min(6, category_depth + 2)),
            "category_depth",
            "medium",
        )

    normalized_type = element_type.lower().replace(
        " ",
        "",
    )

    if normalized_type in {
        "sectionheader",
        "header",
        "heading",
    }:
        return 3, "element_type_fallback", "low"

    if normalized_type == "title":

        if NUMBERED_SECTION_PATTERN.match(text):
            return 2, "numbered_section_fallback", "low"

        return 3, "title_fallback", "low"

    return 3, "default_fallback", "low"


def update_heading_path(
    heading_path: list[str],
    heading: str,
    level: int,
) -> list[str]:

    updated = list(heading_path)

    # H2 = document section, H3 = subsection, etc.
    depth = max(0, level - 2)

    updated = updated[:depth]
    updated.append(clean_text(heading))

    return updated


# =========================================================
# Element conversion
# =========================================================

def render_element_block(
    element: dict[str, Any],
    *,
    document_id: str,
    page_number: Any,
    block_index: int,
    heading_path: list[str],
) -> tuple[str, list[str]]:

    metadata = get_value(
        element,
        "metadata",
        default={},
    ) or {}

    element_type = clean_text(
        get_value(
            element,
            "type",
            "category",
            default="",
        )
    )

    element_id = get_value(
        element,
        "element_id",
        "id",
        default=get_value(metadata, "element_id"),
    )

    coordinates = get_value(
        metadata,
        "coordinates",
    )

    # -----------------------------------------------------
    # HTML table
    # -----------------------------------------------------

    table_html = get_value(
        element,
        "table_html",
        "text_as_html",
        default=get_value(
            metadata,
            "text_as_html",
        ),
    )

    if table_html:

        table_data = extract_html_table(table_html)

        rendered, block_type = render_table(
            table_data,
            element_type,
        )

        if rendered:

            table_id = element_id or create_stable_id(
                document_id,
                page_number,
                block_index,
                "table",
            )

            block_metadata = create_block_metadata(
                document_id=document_id,
                page_number=page_number,
                block_type=block_type,
                block_index=block_index,
                content=rendered,
                heading_path=heading_path,
                element_id=element_id,
                coordinates=coordinates,
                extra={
                    "table_id": table_id,
                    "row_count": len(table_data["rows"]),
                    "column_count": len(table_data["headers"]),
                    "headers": table_data["headers"],
                    "source_format": "html",
                },
            )

            return wrap_block(rendered, block_metadata), heading_path

    # -----------------------------------------------------
    # Structured table data
    # -----------------------------------------------------

    table_data = get_value(
        element,
        "table_data",
    )

    if table_data:

        normalized = normalize_table_data(table_data)

        rendered, block_type = render_table(
            normalized,
            element_type,
        )

        if rendered:

            table_id = element_id or create_stable_id(
                document_id,
                page_number,
                block_index,
                "table",
            )

            block_metadata = create_block_metadata(
                document_id=document_id,
                page_number=page_number,
                block_type=block_type,
                block_index=block_index,
                content=rendered,
                heading_path=heading_path,
                element_id=element_id,
                coordinates=coordinates,
                extra={
                    "table_id": table_id,
                    "row_count": len(normalized["rows"]),
                    "column_count": len(normalized["headers"]),
                    "headers": normalized["headers"],
                    "source_format": "structured_data",
                },
            )

            return wrap_block(rendered, block_metadata), heading_path

    # -----------------------------------------------------
    # Existing Markdown table
    # -----------------------------------------------------

    table_markdown = get_value(
        element,
        "table_markdown",
    )

    if table_markdown:

        rendered = preserve_markdown_layout(
            table_markdown
        )

        block_metadata = create_block_metadata(
            document_id=document_id,
            page_number=page_number,
            block_type="table",
            block_index=block_index,
            content=rendered,
            heading_path=heading_path,
            element_id=element_id,
            coordinates=coordinates,
            extra={
                "table_id": element_id or create_stable_id(
                    document_id,
                    page_number,
                    block_index,
                    "table",
                ),
                "source_format": "markdown",
            },
        )

        return wrap_block(rendered, block_metadata), heading_path

    # -----------------------------------------------------
    # Ordinary text
    # -----------------------------------------------------

    text = clean_text(
        get_value(
            element,
            "text",
            "text_content",
            default="",
        )
    )

    if not text:
        return "", heading_path

    block_type = classify_text_block(
        text,
        element_type,
    )

    rendered = text
    updated_heading_path = list(heading_path)

    # -----------------------------------------------------
    # Heading
    # -----------------------------------------------------

    if block_type == "heading":

        heading_level, level_source, confidence = get_heading_level(
            element_type,
            metadata,
            text,
        )

        rendered = (
            "#" * heading_level
            + " "
            + text
        )

        updated_heading_path = update_heading_path(
            heading_path,
            text,
            heading_level,
        )

        block_metadata = create_block_metadata(
            document_id=document_id,
            page_number=page_number,
            block_type="heading",
            block_index=block_index,
            content=rendered,
            heading_path=updated_heading_path,
            element_id=element_id,
            coordinates=coordinates,
            extra={
                "heading_level": heading_level,
                "heading_level_source": level_source,
                "heading_level_confidence": confidence,
            },
        )

        return wrap_block(rendered, block_metadata), updated_heading_path

    # -----------------------------------------------------
    # List
    # -----------------------------------------------------

    if block_type == "list":
        rendered = f"- {text}"

    # -----------------------------------------------------
    # Warning / note
    # -----------------------------------------------------

    if block_type == "warning":
        rendered = f"> **Warning:** {text}"

    elif block_type == "note":
        rendered = f"> **Note:** {text}"

    block_metadata = create_block_metadata(
        document_id=document_id,
        page_number=page_number,
        block_type=block_type,
        block_index=block_index,
        content=rendered,
        heading_path=heading_path,
        element_id=element_id,
        coordinates=coordinates,
    )

    return wrap_block(rendered, block_metadata), updated_heading_path


# =========================================================
# Markdown fallback parsing
# =========================================================

def split_markdown_blocks(
    markdown: str,
) -> list[dict[str, str]]:

    lines = preserve_markdown_layout(
        markdown
    ).splitlines()

    blocks = []
    current = []
    current_type = None

    def flush():

        nonlocal current, current_type

        content = "\n".join(current).strip()

        if content:
            blocks.append({
                "type": current_type or "text",
                "content": content,
            })

        current = []
        current_type = None

    index = 0

    while index < len(lines):

        line = lines[index]
        stripped = line.strip()

        if not stripped:
            flush()
            index += 1
            continue

        # Heading
        if re.match(r"^#{1,6}\s+", stripped):

            flush()

            blocks.append({
                "type": "heading",
                "content": stripped,
            })

            index += 1
            continue

        # Markdown table
        if (
            stripped.startswith("|")
            and index + 1 < len(lines)
            and re.match(
                r"^\s*\|?[\s:|-]+\|[\s:|-]*$",
                lines[index + 1],
            )
        ):

            flush()

            table_lines = [
                line,
                lines[index + 1],
            ]

            index += 2

            while (
                index < len(lines)
                and lines[index].strip().startswith("|")
            ):
                table_lines.append(lines[index])
                index += 1

            blocks.append({
                "type": "table",
                "content": "\n".join(table_lines),
            })

            continue

        # Lists
        if re.match(
            r"^\s*(?:[-*+]|\d+[.)])\s+",
            stripped,
        ):

            if current_type != "list":
                flush()
                current_type = "list"

            current.append(stripped)
            index += 1
            continue

        # Blockquotes
        if stripped.startswith(">"):

            flush()

            quoted_text = stripped.lstrip("> ").strip()

            block_type = (
                "warning"
                if WARNING_PATTERN.match(quoted_text)
                else "note"
            )

            blocks.append({
                "type": block_type,
                "content": stripped,
            })

            index += 1
            continue

        # Paragraph
        if current_type != "text":
            flush()
            current_type = "text"

        current.append(stripped)
        index += 1

    flush()

    return blocks


def render_page_from_markdown(
    page: dict[str, Any],
    *,
    document_id: str,
    page_number: Any,
    heading_path: list[str] | None = None,
) -> tuple[str, list[str]]:

    markdown = get_value(
        page,
        "markdown",
        "text_content",
        default="",
    )

    if not markdown:
        return "", list(heading_path or [])

    blocks = split_markdown_blocks(markdown)

    output = []
    current_heading_path = list(heading_path or [])

    for index, block in enumerate(blocks, start=1):

        block_type = block["type"]
        content = block["content"]

        if block_type == "heading":

            match = re.match(
                r"^(#{1,6})\s+(.+)$",
                content,
            )

            if match:

                level = len(match.group(1))
                heading_text = match.group(2)

                current_heading_path = update_heading_path(
                    current_heading_path,
                    heading_text,
                    level,
                )

        metadata_extra = {
            "source": "markdown_fallback",
        }

        if block_type == "heading":
            metadata_extra.update({
                "heading_level": level,
                "heading_level_source": "markdown_source",
                "heading_level_confidence": "high",
            })

        block_metadata = create_block_metadata(
            document_id=document_id,
            page_number=page_number,
            block_type=block_type,
            block_index=index,
            content=content,
            heading_path=current_heading_path,
            extra=metadata_extra,
        )

        output.append(
            wrap_block(content, block_metadata)
        )

    return (
        "\n\n".join(output),
        current_heading_path,
    )


# =========================================================
# Page conversion
# =========================================================

def remove_document_footer(text: str) -> str:

    text = DOCUMENT_FOOTER_PATTERN.sub(
        "",
        text,
    )

    return preserve_markdown_layout(text)


def render_page_from_elements(
    page: dict[str, Any],
    *,
    document_id: str,
    page_number: Any,
    heading_path: list[str] | None = None,
) -> tuple[str, list[str]]:

    elements = page.get("elements") or []

    rendered_elements = []
    current_heading_path = list(heading_path or [])

    for index, element in enumerate(elements, start=1):

        if not isinstance(element, dict):
            continue

        rendered, current_heading_path = render_element_block(
            element,
            document_id=document_id,
            page_number=page_number,
            block_index=index,
            heading_path=current_heading_path,
        )

        if rendered:
            rendered_elements.append(rendered)

    return (
        "\n\n".join(rendered_elements),
        current_heading_path,
    )


def render_page(
    page: dict[str, Any],
    *,
    document_id: str = "unknown",
    heading_path: list[str] | None = None,
) -> str:

    page_number = page.get(
        "page_number",
        "?",
    )

    elements = page.get("elements") or []

    if elements:

        content, updated_heading_path = render_page_from_elements(
            page,
            document_id=document_id,
            page_number=page_number,
            heading_path=heading_path,
        )

    else:

        content, updated_heading_path = render_page_from_markdown(
            page,
            document_id=document_id,
            page_number=page_number,
            heading_path=heading_path,
        )

    # Update the caller's shared heading context.
    if heading_path is not None:
        heading_path[:] = updated_heading_path

    content = remove_document_footer(content)

    content = PAGE_HEADING_PATTERN.sub(
        "",
        content,
    ).strip()

    if not content:
        return ""

    page_metadata = compact_json({
        "page": page_number,
        "document_id": document_id,
    })

    return (
        f"<!-- page-start: {page_metadata} -->\n\n"
        f"{content}\n\n"
        f"<!-- page-end: {page_number} -->"
    )


# =========================================================
# Full document conversion
# =========================================================

def convert_extraction_to_markdown(
    extraction: dict[str, Any],
) -> str:

    pages = extraction.get(
        "pages",
        [],
    )

    if not isinstance(pages, list):
        raise ValueError("'pages' must be a list.")

    document_title = Path(
        extraction.get(
            "file_name",
            "extracted_document.pdf",
        )
    ).stem

    document_id = clean_text(
        extraction.get(
            "pdf_id",
            document_title,
        )
    )

    output = [
        f"# {document_title}",
        "",
        f"**PDF ID:** {document_id}",
        f"**Total pages:** {extraction.get('total_pages', len(pages))}",
        "",
        "<!-- document-structure: "
        '{"format":"structure-aware-markdown","version":2} -->',
        "",
        "---",
        "",
    ]

    # Important: maintain section context across pages.
    heading_path = []

    for page in pages:

        if not isinstance(page, dict):
            continue

        page_number = page.get(
            "page_number",
            "?",
        )

        page_status = page.get(
            "page_status",
            "unknown",
        )

        if page_status != "success":

            output.extend([
                f"## Page {page_number}",
                "",
                f"> Extraction status: {page_status}",
            ])

            error = page.get("error_message")

            if error:
                output.append(f"> Error: {error}")

            output.extend([
                "",
                "---",
                "",
            ])

            continue

        page_content = render_page(
            page,
            document_id=document_id,
            heading_path=heading_path,
        )

        if not page_content:
            continue

        output.extend([
            f"## Page {page_number}",
            "",
            page_content,
            "",
            "---",
            "",
        ])

    return preserve_markdown_layout(
        "\n".join(output)
    ) + "\n"


# =========================================================
# File handling
# =========================================================

def convert_json_file(
    input_path: str,
    output_path: str,
) -> None:

    input_file = Path(input_path)
    output_file = Path(output_path)

    if not input_file.exists():
        raise FileNotFoundError(
            f"Input JSON not found: {input_file}"
        )

    with input_file.open(
        "r",
        encoding="utf-8",
    ) as file:
        extraction = json.load(file)

    markdown = convert_extraction_to_markdown(
        extraction
    )

    output_file.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_file.write_text(
        markdown,
        encoding="utf-8",
    )

    pages = extraction.get("pages", [])

    print("\nMarkdown conversion completed.")
    print(f"Input:  {input_file}")
    print(f"Output: {output_file}")
    print(f"Pages:  {len(pages)}")
    print(f"Size:   {len(markdown):,} characters")


# =========================================================
# API wrapper
# =========================================================

class MarkdownReconstructor:
    """Public API for Markdown reconstruction."""

    def reconstruct(
        self,
        pages: list[dict[str, Any]],
        document_id: str = "unknown",
        file_name: str = "document.pdf",
    ) -> str:

        extraction = {
            "pdf_id": document_id,
            "file_name": file_name,
            "total_pages": len(pages),
            "pages": pages,
        }

        return convert_extraction_to_markdown(
            extraction
        )

    def page_to_markdown(
        self,
        page: dict[str, Any],
    ) -> str:

        return render_page(page)


markdown_reconstructor = MarkdownReconstructor()


# =========================================================
# CLI
# =========================================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description=(
            "Convert PDF extraction JSON "
            "into structure-aware Markdown."
        )
    )

    parser.add_argument(
        "--input",
        required=True,
        help="Path to extraction JSON file.",
    )

    parser.add_argument(
        "--output",
        default="data/processed/document.md",
        help="Output Markdown file path.",
    )

    args = parser.parse_args()

    convert_json_file(
        input_path=args.input,
        output_path=args.output,
    )
