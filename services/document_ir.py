from __future__ import annotations

import json
import re

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------
# 1. Structured Document IR Models
# ---------------------------------------------------------

@dataclass
class TableRowData:
    row_index: int
    cells: list[str]


@dataclass
class TableData:
    table_id: str
    headers: list[str]
    rows: list[TableRowData]

    source_format: str | None = None
    extraction_status: str = "complete"


@dataclass
class FormFieldData:
    label: str
    value: str | None

    value_status: str = "present"
    field_type: str | None = None
    confidence: float | None = None

    raw_text: str | None = None
    source_block_id: str | None = None
    source_page: int | None = None
    coordinates: dict[str, Any] | None = None


@dataclass
class FormData:
    form_id: str
    title: str | None
    fields: list[FormFieldData]

    extraction_status: str = "complete"


@dataclass
class ListItemData:
    text: str
    level: int = 0
    children: list[ListItemData] = field(default_factory=list)


@dataclass
class ListData:
    items: list[ListItemData]


@dataclass
class DocumentBlock:
    block_id: str
    block_type: str
    content: str

    document_id: str | None = None
    page: int | None = None
    element_id: str | None = None
    block_index: int | None = None

    heading_path: list[str] = field(default_factory=list)
    heading_level: int | None = None
    heading_level_source: str | None = None
    heading_level_confidence: str | None = None

    coordinates: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    structured_data: (
        TableData | FormData | ListData | None
    ) = None


@dataclass
class DocumentIR:
    document_id: str
    source_file: str
    title: str | None = None
    total_pages: int = 0
    blocks: list[DocumentBlock] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def save_json(self, output_path: str | Path) -> None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open("w", encoding="utf-8") as file:
            json.dump(
                self.to_dict(),
                file,
                indent=2,
                ensure_ascii=False
            )


# ---------------------------------------------------------
# 2. Document IR Builder
# ---------------------------------------------------------

class DocumentIRBuilder:

    BLOCK_START = re.compile(
        r"<!--\s*block-start:\s*(\{.*?\})\s*-->",
        re.DOTALL
    )

    BLOCK_END = re.compile(
        r"<!--\s*block-end:\s*(.*?)\s*-->"
    )

    PAGE_START = re.compile(
        r"<!--\s*page-start:\s*(\{.*?\})\s*-->",
        re.DOTALL
    )

    MARKDOWN_HEADING = re.compile(
        r"^\s{0,3}#{1,6}\s+"
    )

    WHITESPACE = re.compile(r"\s+")


    @classmethod
    def _parse_form(
        cls,
        content: str,
        metadata: dict[str, Any],
        block_id: str,
        page: int | None = None,
        coordinates: dict[str, Any] | None = None,
    ) -> FormData:
        """Parse Markdown form fields into canonical structured data."""

        fields: list[FormFieldData] = []
        form_title = None
        unparsed_lines = []

        
        field_pattern = re.compile(
            r"^\s*(?:[-*+]\s*)?"
            r"\*\*(?P<label>.+?)"
            r"(?::\*\*|\*\*)\s*:?\s*"
            r"(?P<value>.*)$"
        )


        for line in content.splitlines():
            stripped = line.strip()

            if not stripped:
                continue

            # Capture a form title, but do not treat it as a field.
            heading_match = re.match(r"^#{1,6}\s+(.+)$", stripped)

            if heading_match:
                if form_title is None:
                    form_title = heading_match.group(1).strip()
                continue

            match = field_pattern.match(line)

            if not match:
                unparsed_lines.append(stripped)
                continue

            label = match.group("label").strip()
            raw_value = match.group("value").strip()

            normalized_value = raw_value.casefold()

            if normalized_value in {
                "not provided",
                "not provided.",
            }:
                value = None
                value_status = "not_provided"
            elif normalized_value in {"illegible", "illegible."}:
                value = None
                value_status = "illegible"
            elif normalized_value in {"not extracted", "not extracted."}:
                value = None
                value_status = "not_extracted"
            elif normalized_value in {"uncertain", "uncertain."}:
                value = None
                value_status = "uncertain"
            else:
                value = raw_value or None
                value_status = "present" if value else "not_provided"

            fields.append(
                FormFieldData(
                    label=label,
                    value=value,
                    value_status=value_status,
                    raw_text=stripped,
                    source_block_id=block_id,
                    source_page=page,
                    coordinates=coordinates,
                )
            )

        if not fields:
            raise ValueError(
                f"No form fields could be extracted from block '{block_id}'."
            )

        return FormData(
            form_id=(
                metadata.get("form_id")
                or metadata.get("table_id")
                or block_id
            ),
            title=(
                metadata.get("form_title")
                or form_title
            ),
            fields=fields,
            extraction_status=(
                "partial" if unparsed_lines else "complete"
            ),
        )

    @classmethod
    def _parse_list(
        cls,
        content: str,
        metadata: dict[str, Any],
        block_id: str,
    ) -> ListData:
        """Parse Markdown lists into canonical structured list data.

        Supports unordered (-, *, +) and ordered (1., 2.) lists,
        nested indentation, and continuation lines.
        """

        list_item_pattern = re.compile(
            r"^\s*(?:[-*+]\s+|\d+\.\s+)(?P<text>.*)$"
        )

        flat_items: list[tuple[int, str]] = []

        for line in content.splitlines():
            stripped = line.strip()
            if not stripped:
                continue

            match = list_item_pattern.match(line)
            if not match:
                continue

            text = match.group("text").strip()
            leading = line[: len(line) - len(line.lstrip())]
            level = max(0, len(leading) // 2)

            flat_items.append((level, text))

        if not flat_items:
            raise ValueError(
                f"No list items could be extracted from block '{block_id}'."
            )

        root_items: list[ListItemData] = []
        stack: list[tuple[int, ListItemData]] = []

        for level, text in flat_items:
            item = ListItemData(text=text, level=level)

            while stack and stack[-1][0] >= level:
                stack.pop()

            if stack:
                stack[-1][1].children.append(item)
            else:
                root_items.append(item)

            stack.append((level, item))

        return ListData(items=root_items)

    @classmethod
    def _parse_markdown_table(
        cls,
        content: str,
        metadata: dict[str, Any],
        block_id: str,
    ) -> TableData:
        """Parse a Markdown table into canonical structured table data."""

        def split_row(line: str) -> list[str]:
            """Split a Markdown table row while preserving escaped pipes."""
            line = line.strip()

            if line.startswith("|"):
                line = line[1:]

            if line.endswith("|") and not line.endswith("\\|"):
                line = line[:-1]

            cells = []
            current = []
            escaped = False

            for char in line:
                if char == "|" and not escaped:
                    cells.append("".join(current).strip())
                    current = []
                    continue

                if char == "\\" and not escaped:
                    escaped = True
                    current.append(char)
                    continue

                escaped = False
                current.append(char)

            cells.append("".join(current).strip())

            return [cell.replace("\\|", "|") for cell in cells]

        def is_separator_row(cells: list[str]) -> bool:
            return bool(cells) and all(
                re.fullmatch(r":?-{3,}:?", cell.replace(" ", ""))
                for cell in cells
            )

        table_lines = [
            line.strip()
            for line in content.splitlines()
            if line.strip().startswith("|")
            and line.strip().endswith("|")
        ]

        if len(table_lines) < 2:
            raise ValueError(
                f"Invalid Markdown table in block '{block_id}': "
                "expected a header and at least one separator or data row."
            )

        parsed_rows = [split_row(line) for line in table_lines]

        headers = parsed_rows[0]

        if not headers or not any(headers):
            raise ValueError(
                f"Invalid Markdown table in block '{block_id}': empty headers."
            )

        expected_columns = len(headers)

        data_rows = []

        for row in parsed_rows[1:]:
            if is_separator_row(row):
                continue

            if len(row) != expected_columns:
                raise ValueError(
                    f"Invalid Markdown table in block '{block_id}': "
                    f"expected {expected_columns} columns, found {len(row)}."
                )

            data_rows.append(row)

        if not data_rows:
            raise ValueError(
                f"Invalid Markdown table in block '{block_id}': no data rows found."
            )

        return TableData(
            table_id=(
                metadata.get("table_id")
                or metadata.get("id")
                or block_id
            ),
            headers=headers,
            rows=[
                TableRowData(
                    row_index=index,
                    cells=cells,
                )
                for index, cells in enumerate(data_rows)
            ],
            source_format=metadata.get("source_format", "markdown"),
            extraction_status="complete",
        )

    def build(
        self,
        markdown_path: str | Path,
        document_id: str,
        source_file: str | None = None
    ) -> DocumentIR:

        path = Path(markdown_path)

        markdown = path.read_text(encoding="utf-8")

        document = DocumentIR(
            document_id=document_id,
            source_file=source_file or path.name
        )

        lines = markdown.splitlines()

        current_page = None
        current_metadata = None
        current_content = []

        for line in lines:

            # ---------------------------------------------
            # Page marker
            # ---------------------------------------------

            page_match = self.PAGE_START.search(line)

            if page_match:
                try:
                    page_data = json.loads(page_match.group(1))

                    current_page = page_data.get("page")

                    if current_page is not None:
                        document.total_pages = max(
                            document.total_pages,
                            current_page
                        )

                except (json.JSONDecodeError, TypeError):
                    pass

                continue

            # ---------------------------------------------
            # Block start
            # ---------------------------------------------

            block_match = self.BLOCK_START.search(line)

            if block_match:

                # Flush unfinished previous block.
                if current_metadata is not None:
                    self._append_block(
                        document,
                        current_metadata,
                        current_content,
                        current_page
                    )

                try:
                    current_metadata = json.loads(
                        block_match.group(1)
                    )
                except json.JSONDecodeError:
                    current_metadata = None

                current_content = []

                continue

            # ---------------------------------------------
            # Block end
            # ---------------------------------------------

            end_match = self.BLOCK_END.search(line)

            if end_match:

                if current_metadata is not None:
                    self._append_block(
                        document,
                        current_metadata,
                        current_content,
                        current_page
                    )

                current_metadata = None
                current_content = []

                continue

            # ---------------------------------------------
            # Block content
            # ---------------------------------------------

            if current_metadata is not None:
                current_content.append(line)

        # ---------------------------------------------
        # Handle unfinished final block
        # ---------------------------------------------

        if current_metadata is not None:
            self._append_block(
                document,
                current_metadata,
                current_content,
                current_page
            )

        # ---------------------------------------------
        # Resolve actual document title
        # ---------------------------------------------

        self._resolve_document_title(document)

        return document

    # -----------------------------------------------------
    # 3. Append Block
    # -----------------------------------------------------

    @classmethod
    def _append_block(
        self,
        ir: DocumentIR,
        metadata: dict[str, Any],
        content: str,
        current_page: int | None,
    ) -> None:
        if isinstance(content, list):
            content = "\n".join(content)

        content = content.strip()

        if not content:
            return

        block_type = metadata.get("block_type") or metadata.get("type", "text")
        block_id = metadata.get("block_id") or metadata.get("id")

        if not block_id:
            block_id = f"block_{len(ir.blocks) + 1}"

        structured_data = None
        extra_metadata = {}

        known_keys = {
            "block_id",
            "block_type",
            "document_id",
            "page",
            "element_id",
            "block_index",
            "heading_path",
            "heading_level",
            "heading_level_source",
            "heading_level_confidence",
            "coordinates",
        }

        extra_metadata = {
            key: value
            for key, value in metadata.items()
            if key not in known_keys
        }

        if block_type == "heading":
            content = self._clean_heading_content(content)

        if block_type == "table":
            try:
                structured_data = self._parse_markdown_table(
                    content=content,
                    metadata=metadata,
                    block_id=block_id,
                )
            except ValueError as exc:
                # Preserve original content and record the parsing failure.
                extra_metadata["structured_extraction_status"] = "failed"
                extra_metadata["structured_extraction_error"] = str(exc)

        
        if block_type == "form":
            try:
                structured_data = self._parse_form(
                    content=content,
                    metadata=metadata,
                    block_id=block_id,
                    page=metadata.get("page", current_page),
                    coordinates=metadata.get("coordinates"),
                )
            except ValueError as exc:
                extra_metadata["structured_extraction_status"] = "failed"
                extra_metadata["structured_extraction_error"] = str(exc)


        if block_type == "list":
            try:
                structured_data = self._parse_list(
                    content=content,
                    metadata=metadata,
                    block_id=block_id,
                )
            except ValueError as exc:
                extra_metadata["structured_extraction_status"] = "failed"
                extra_metadata["structured_extraction_error"] = str(exc)


        heading_path = metadata.get("heading_path", [])

        if isinstance(heading_path, str):
            heading_path = [heading_path]

        block = DocumentBlock(
            block_id=block_id,
            block_type=block_type,
            content=content,
            document_id=metadata.get("document_id", ir.document_id),
            page=metadata.get("page", current_page),
            element_id=metadata.get("element_id"),
            block_index=metadata.get("block_index"),
            heading_path=heading_path,
            heading_level=metadata.get("heading_level"),
            heading_level_source=metadata.get("heading_level_source"),
            heading_level_confidence=metadata.get(
                "heading_level_confidence"
            ),
            coordinates=metadata.get("coordinates"),
            metadata=extra_metadata,
            structured_data=structured_data,
        )

        ir.blocks.append(block)


    # -----------------------------------------------------
    # 4. Heading Content Normalization
    # -----------------------------------------------------

    @classmethod
    def _clean_heading_content(cls, content: str) -> str:

        cleaned = content.strip()

        # Remove Markdown heading prefixes.
        cleaned = cls.MARKDOWN_HEADING.sub("", cleaned)

        # Normalize newlines and repeated whitespace.
        cleaned = cls._normalize_whitespace(cleaned)

        return cleaned

    # -----------------------------------------------------
    # 5. General Whitespace Normalization
    # -----------------------------------------------------

    @classmethod
    def _normalize_whitespace(cls, value: str) -> str:

        return cls.WHITESPACE.sub(" ", value).strip()

    # -----------------------------------------------------
    # 6. Resolve Document Title
    # -----------------------------------------------------

    @staticmethod
    def _resolve_document_title(document: DocumentIR) -> None:

        # Prefer the first actual heading block on page 1.
        for block in document.blocks:

            if (
                block.block_type == "heading"
                and block.page == 1
                and block.content.strip()
            ):
                document.title = block.content
                return

        # Fallback: first heading block anywhere in document.
        for block in document.blocks:

            if block.block_type == "heading" and block.content.strip():
                document.title = block.content
                return


# ---------------------------------------------------------
# 7. Execute
# ---------------------------------------------------------

if __name__ == "__main__":

    builder = DocumentIRBuilder()

    document = builder.build(
        markdown_path="data/markdowns/openreach_ftto_fttc_agentic_rag_corpus.md",
        document_id="cb7b1a4"
    )

    document.save_json(
        "data/document_ir.json"
    )

    print("\nDocument IR created successfully")

    print(f"Document title: {document.title}")
    print(f"Total pages: {document.total_pages}")
    print(f"Total blocks: {len(document.blocks)}")

    print("\nBlock type distribution:")

    block_types = sorted({
        block.block_type
        for block in document.blocks
    })

    for block_type in block_types:

        count = sum(
            block.block_type == block_type
            for block in document.blocks
        )

        print(f"{block_type}: {count}")
