
"""Structure-aware document chunking engine."""

from __future__ import annotations

import tiktoken


class TokenCounter:
    """Counts and manages tokens for text chunking."""

    def __init__(
        self,
        model_name: str = "text-embedding-3-small",
        encoding_name: str | None = None,
    ) -> None:
        self.model_name = model_name

        if encoding_name:
            self.encoding = tiktoken.get_encoding(encoding_name)
        else:
            self.encoding = tiktoken.encoding_for_model(model_name)

    def count(self, text: str) -> int:
        """Return the number of tokens in the supplied text."""
        if not text:
            return 0

        return len(self.encoding.encode(text))

    def encode(self, text: str) -> list[int]:
        """Convert text into token IDs."""
        return self.encoding.encode(text)

    def decode(self, tokens: list[int]) -> str:
        """Convert token IDs back into text."""
        return self.encoding.decode(tokens)

    def truncate(self, text: str, max_tokens: int) -> str:
        """Return text limited to the specified token count."""
        if max_tokens <= 0 or not text:
            return ""

        tokens = self.encode(text)

        if len(tokens) <= max_tokens:
            return text

        return self.decode(tokens[:max_tokens])




import re
from dataclasses import dataclass


@dataclass
class ProseSegment:
    """Intermediate prose chunk before DocumentChunk creation."""

    text: str
    token_count: int
    chunk_index: int
    overlap_tokens: int = 0


class ProseChunker:
    """Splits prose into token-bounded, semantically coherent segments."""

    def __init__(
        self,
        token_counter: TokenCounter,
        target_tokens: int = 500,
        max_tokens: int = 700,
        overlap_tokens: int = 75,
        min_tokens: int = 100,
    ) -> None:
        if not 0 < min_tokens <= target_tokens <= max_tokens:
            raise ValueError("Expected min_tokens <= target_tokens <= max_tokens.")

        if overlap_tokens < 0 or overlap_tokens >= max_tokens:
            raise ValueError("Invalid overlap_tokens value.")

        self.token_counter = token_counter
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens
        self.overlap_tokens = overlap_tokens
        self.min_tokens = min_tokens

    def _split_into_units(self, text: str) -> list[str]:
        """Split text into paragraphs, then sentences when necessary."""

        paragraphs = [
            paragraph.strip()
            for paragraph in re.split(r"\n\s*\n", text)
            if paragraph.strip()
        ]

        units = []

        for paragraph in paragraphs:
            if self.token_counter.count(paragraph) <= self.max_tokens:
                units.append(paragraph)
                continue

            sentences = re.split(r"(?<=[.!?])\s+", paragraph)

            for sentence in sentences:
                sentence = sentence.strip()

                if sentence:
                    units.append(sentence)

        return units

    def _split_oversized_unit(self, text: str) -> list[str]:
        """Hard-split a unit only when sentence-level splitting is insufficient."""

        tokens = self.token_counter.encode(text)
        parts = []

        for start in range(0, len(tokens), self.max_tokens):
            part = self.token_counter.decode(
                tokens[start:start + self.max_tokens]
            ).strip()

            if part:
                parts.append(part)

        return parts

    def chunk(self, text: str) -> list[ProseSegment]:
        """Convert prose into overlapping, token-bounded segments."""

        if not text or not text.strip():
            return []

        units = self._split_into_units(text)
        normalized_units = []

        for unit in units:
            if self.token_counter.count(unit) > self.max_tokens:
                normalized_units.extend(
                    self._split_oversized_unit(unit)
                )
            else:
                normalized_units.append(unit)

        chunks = []
        current_units = []
        current_tokens = 0
        previous_text = ""

        def emit():
            nonlocal current_units, current_tokens, previous_text

            if not current_units:
                return

            chunk_text = "\n\n".join(current_units).strip()

            chunks.append(
                ProseSegment(
                    text=chunk_text,
                    token_count=self.token_counter.count(chunk_text),
                    chunk_index=len(chunks),
                    overlap_tokens=(
                        self.token_counter.count(previous_text)
                        if previous_text else 0
                    ),
                )
            )

            previous_text = chunk_text
            current_units = []
            current_tokens = 0

        for unit in normalized_units:
            unit_tokens = self.token_counter.count(unit)

            if (
                current_units
                and current_tokens + unit_tokens > self.target_tokens
            ):
                emit()

                overlap = self.token_counter.truncate(
                    previous_text,
                    self.overlap_tokens,
                )

                if overlap:
                    current_units = [overlap]
                    current_tokens = self.token_counter.count(overlap)

            if current_units and current_tokens + unit_tokens > self.max_tokens:
                emit()

            if unit_tokens > self.max_tokens:
                for part in self._split_oversized_unit(unit):
                    current_units = [part]
                    current_tokens = self.token_counter.count(part)
                    emit()
                continue

            current_units.append(unit)
            current_tokens += unit_tokens

        emit()

        return chunks




@dataclass
class TableSegment:
    """Intermediate table chunk."""

    table_id: str
    headers: list[str]
    rows: list[dict]
    text: str
    token_count: int
    chunk_index: int


class TableChunker:
    """Splits tables by complete rows while preserving their headers."""

    def __init__(
        self,
        token_counter: TokenCounter,
        target_tokens: int = 500,
        max_tokens: int = 700,
    ) -> None:
        if target_tokens <= 0 or max_tokens < target_tokens:
            raise ValueError("Invalid table token limits.")

        self.token_counter = token_counter
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens

    def _render_table(
        self,
        headers: list[str],
        rows: list[dict],
    ) -> str:
        """Render structured rows as readable header-value text."""

        lines = []

        for row in rows:
            values = []

            for cell in row.get("cells", []):
                index = cell["column_index"]

                if index >= len(headers):
                    raise ValueError(
                        f"Column index {index} exceeds header count."
                    )

                values.append(
                    f"{headers[index]}: {cell['value']}"
                )

            lines.append("\n".join(values))

        return "\n\n".join(lines)

    def chunk(
        self,
        table_id: str,
        headers: list[str],
        rows: list[dict],
    ) -> list[TableSegment]:
        """Group complete table rows into token-bounded segments."""

        if not headers:
            raise ValueError("Table headers cannot be empty.")

        if not rows:
            return []

        header_text = " | ".join(headers)
        header_tokens = self.token_counter.count(header_text)

        if header_tokens >= self.max_tokens:
            raise ValueError("Table headers exceed maximum token limit.")

        segments = []
        current_rows = []

        def emit():
            if not current_rows:
                return

            text = (
                f"Headers: {header_text}\n\n"
                f"{self._render_table(headers, current_rows)}"
            )

            segments.append(
                TableSegment(
                    table_id=table_id,
                    headers=headers.copy(),
                    rows=current_rows.copy(),
                    text=text,
                    token_count=self.token_counter.count(text),
                    chunk_index=len(segments),
                )
            )

            current_rows.clear()

        for row in rows:
            candidate_rows = current_rows + [row]

            candidate_text = (
                f"Headers: {header_text}\n\n"
                f"{self._render_table(headers, candidate_rows)}"
            )

            candidate_tokens = self.token_counter.count(candidate_text)

            if current_rows and candidate_tokens > self.target_tokens:
                emit()

                candidate_rows = [row]
                candidate_text = (
                    f"Headers: {header_text}\n\n"
                    f"{self._render_table(headers, candidate_rows)}"
                )
                candidate_tokens = self.token_counter.count(candidate_text)

            if candidate_tokens > self.max_tokens:
                if current_rows:
                    emit()

                oversized_row_text = (
                    f"Headers: {header_text}\n\n"
                    f"{self._render_table(headers, [row])}"
                )

                if self.token_counter.count(oversized_row_text) > self.max_tokens:
                    raise ValueError(
                        f"Table row {row.get('row_index')} exceeds "
                        "maximum token limit. Row-level cell splitting "
                        "requires a separate strategy."
                    )

                current_rows.append(row)
                emit()
                continue

            current_rows.append(row)

        emit()

        return segments





@dataclass
class FormSegment:
    """Intermediate form chunk."""

    form_id: str
    title: str | None
    fields: list[dict]
    text: str
    token_count: int
    chunk_index: int


class FormChunker:
    """Groups form fields without losing extraction information."""

    def __init__(
        self,
        token_counter: TokenCounter,
        target_tokens: int = 500,
        max_tokens: int = 700,
    ) -> None:
        if target_tokens <= 0 or max_tokens < target_tokens:
            raise ValueError("Invalid form token limits.")

        self.token_counter = token_counter
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens

    def _render_fields(self, fields: list[dict]) -> str:
        """Render fields while retaining their extraction status."""

        lines = []

        for field in fields:
            label = field.get("label") or "Unlabelled field"
            value = field.get("value")
            status = field.get("value_status", "uncertain")

            if hasattr(status, "value"):
                status = status.value

            value_text = (
                str(value) if value is not None else "[No extracted value]"
            )

            line = f"{label}: {value_text} [Status: {status}]"

            if field.get("raw_text"):
                line += f" [Raw text: {field['raw_text']}]"

            lines.append(line)

        return "\n".join(lines)

    def chunk(
        self,
        form_id: str,
        fields: list[dict],
        title: str | None = None,
    ) -> list[FormSegment]:
        """Group complete form fields into token-bounded segments."""

        if not fields:
            return []

        title_prefix = f"Form: {title}\n\n" if title else ""

        if self.token_counter.count(title_prefix) >= self.max_tokens:
            raise ValueError("Form title exceeds maximum token limit.")

        segments = []
        current_fields = []

        def render(fields_to_render):
            return (
                title_prefix
                + self._render_fields(fields_to_render)
            )

        def emit():
            if not current_fields:
                return

            text = render(current_fields)

            segments.append(
                FormSegment(
                    form_id=form_id,
                    title=title,
                    fields=current_fields.copy(),
                    text=text,
                    token_count=self.token_counter.count(text),
                    chunk_index=len(segments),
                )
            )

            current_fields.clear()

        for field in fields:
            candidate_fields = current_fields + [field]
            candidate_text = render(candidate_fields)
            candidate_tokens = self.token_counter.count(candidate_text)

            if current_fields and candidate_tokens > self.target_tokens:
                emit()

                candidate_fields = [field]
                candidate_text = render(candidate_fields)
                candidate_tokens = self.token_counter.count(candidate_text)

            if candidate_tokens > self.max_tokens:
                if current_fields:
                    emit()

                raise ValueError(
                    f"Form field '{field.get('label')}' exceeds "
                    "maximum token limit. Field-level splitting "
                    "requires an explicit strategy."
                )

            current_fields.append(field)

        emit()

        return segments


@dataclass
class ListSegment:
    """Intermediate list chunk."""

    list_id: str
    title: str | None
    items: list[dict]
    text: str
    token_count: int
    chunk_index: int


class ListChunker:
    """Groups list items into token-bounded segments preserving hierarchy."""

    def __init__(
        self,
        token_counter: TokenCounter,
        target_tokens: int = 500,
        max_tokens: int = 700,
    ) -> None:
        if target_tokens <= 0 or max_tokens < target_tokens:
            raise ValueError("Invalid list token limits.")

        self.token_counter = token_counter
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens

    def _render_item(self, item: ListItemData) -> str:
        """Render a single list item with indentation for nesting."""
        indent = "  " * item.level
        return f"{indent}- {item.text}"

    def _render_items(self, items: list[ListItemData]) -> str:
        """Render a flat list of items with indentation for nesting."""
        lines = [self._render_item(item) for item in items]
        return "\n".join(lines)

    def _flatten_items(self, items: list[ListItemData]) -> list[ListItemData]:
        """Flatten nested list items into depth-first order preserving hierarchy."""
        flat: list[ListItemData] = []

        def walk(item: ListItemData) -> None:
            flat.append(item)
            for child in item.children:
                walk(child)

        for item in items:
            walk(item)

        return flat

    def chunk(
        self,
        list_id: str,
        items: list[ListItemData],
        title: str | None = None,
    ) -> list[ListSegment]:
        """Group complete list items into token-bounded segments.

        Preserves parent-child hierarchy by keeping items with their
        children together when possible using depth-first ordering.
        """

        if not items:
            return []

        title_prefix = f"List: {title}\n\n" if title else ""

        if self.token_counter.count(title_prefix) >= self.max_tokens:
            raise ValueError("List title exceeds maximum token limit.")

        flat_items = self._flatten_items(items)

        segments = []
        current_items = []

        def render(items_to_render: list[ListItemData]) -> str:
            return title_prefix + self._render_items(items_to_render)

        def emit() -> None:
            if not current_items:
                return

            text = render(current_items)

            segments.append(
                ListSegment(
                    list_id=list_id,
                    title=title,
                    items=[
                        {
                            "text": item.text,
                            "level": item.level,
                            "children": [c.text for c in item.children],
                        }
                        for item in current_items
                    ],
                    text=text,
                    token_count=self.token_counter.count(text),
                    chunk_index=len(segments),
                )
            )

            current_items.clear()

        for item in flat_items:
            candidate_items = current_items + [item]
            candidate_text = render(candidate_items)
            candidate_tokens = self.token_counter.count(candidate_text)

            if current_items and candidate_tokens > self.target_tokens:
                emit()

                candidate_items = [item]
                candidate_text = render(candidate_items)
                candidate_tokens = self.token_counter.count(candidate_text)

            if candidate_tokens > self.max_tokens:
                if current_items:
                    emit()

                single_text = render([item])
                if self.token_counter.count(single_text) > self.max_tokens:
                    raise ValueError(
                        f"List item '{item.text[:50]}...' exceeds "
                        "maximum token limit."
                    )

                current_items.append(item)
                emit()
                continue

            current_items.append(item)

        emit()

        return segments

