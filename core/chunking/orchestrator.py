"""Chunking orchestrator — dispatches DocumentIR blocks to typed chunkers."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from typing import Any

from core.chunking.chunking_engine import (
    FormChunker,
    ListChunker,
    ProseChunker,
    TableChunker,
    TokenCounter,
)
from core.models.chunk_schema import (
    ChunkContent,
    ChunkContext,
    ChunkMetadata,
    ChunkType,
    DocumentChunk,
    FieldValueStatus,
    FormField,
    FormPayload,
    ListItem,
    ListPayload,
    Provenance,
    SchemaVersion,
    SourceCoordinates,
    SourceType,
    StructuredPayload,
    TableCell,
    TablePayload,
    TableRow,
)
from services.document_ir import (
    DocumentBlock,
    DocumentIR,
    DocumentIRBuilder,
    FormData,
    FormFieldData,
    ListData,
    ListItemData,
    TableData,
)


class ChunkingOrchestrator:
    """Orchestrates chunking of DocumentIR blocks into DocumentChunk objects."""

    def __init__(
        self,
        token_counter: TokenCounter | None = None,
        target_tokens: int = 500,
        max_tokens: int = 700,
        overlap_tokens: int = 75,
    ) -> None:
        self.token_counter = token_counter or TokenCounter()
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens
        self.overlap_tokens = overlap_tokens

        self.prose_chunker = ProseChunker(
            self.token_counter,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
        )
        self.table_chunker = TableChunker(
            self.token_counter,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
        )
        self.form_chunker = FormChunker(
            self.token_counter,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
        )
        self.list_chunker = ListChunker(
            self.token_counter,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
        )

        # Heading state maintained across blocks in source order.
        self.heading_path: list[str] = []
        self.heading_level: int | None = None

        # Statistics.
        self.stats = {
            "blocks_processed": 0,
            "blocks_skipped": 0,
            "chunks_created": 0,
            "chunks_by_type": {},
        }

    # -----------------------------------------------------
    # Public API
    # -----------------------------------------------------

    def chunk(self, document_ir: DocumentIR) -> list[DocumentChunk]:
        """Convert a DocumentIR into a list of validated DocumentChunk objects.

        Blocks are processed in source order. Heading blocks update the
        contextual heading state rather than producing chunks. Unsupported
        block types are recorded in stats but not silently discarded.
        """
        chunks: list[DocumentChunk] = []
        sequence = 0

        for block in document_ir.blocks:
            self.stats["blocks_processed"] += 1

            block_type = block.block_type

            # -------------------------------------------------
            # Headings: update context, do not chunk independently.
            # -------------------------------------------------
            if block_type == "heading":
                self._update_heading(block)
                continue

            # -------------------------------------------------
            # Dispatch to typed chunker.
            # -------------------------------------------------
            chunk_type = self._map_block_type(block_type)
            if chunk_type is None:
                self.stats["blocks_skipped"] += 1
                continue

            if chunk_type == ChunkType.PROSE:
                new_chunks = self._chunk_prose(block, document_ir)
            elif chunk_type == ChunkType.TABLE:
                new_chunks = self._chunk_table(block, document_ir)
            elif chunk_type == ChunkType.FORM:
                new_chunks = self._chunk_form(block, document_ir)
            elif chunk_type == ChunkType.LIST:
                new_chunks = self._chunk_list(block, document_ir)
            else:
                self.stats["blocks_skipped"] += 1
                continue

            for segment_chunk in new_chunks:
                segment_chunk.sequence = sequence
                chunks.append(segment_chunk)
                sequence += 1
                self.stats["chunks_created"] += 1
                ct = segment_chunk.chunk_type
                self.stats["chunks_by_type"][ct] = (
                    self.stats["chunks_by_type"].get(ct, 0) + 1
                )

        return chunks

    # -----------------------------------------------------
    # Block-type mapping
    # -----------------------------------------------------

    @staticmethod
    def _map_block_type(block_type: str) -> ChunkType | None:
        mapping = {
            "text": ChunkType.PROSE,
            "prose": ChunkType.PROSE,
            "table": ChunkType.TABLE,
            "form": ChunkType.FORM,
            "list": ChunkType.LIST,
            "warning": ChunkType.WARNING,
            "note": ChunkType.NOTE,
            "code": ChunkType.CODE,
            "image": ChunkType.IMAGE,
            "mixed": ChunkType.MIXED,
        }
        return mapping.get(block_type)

    # -----------------------------------------------------
    # Heading state
    # -----------------------------------------------------

    def _update_heading(self, block: DocumentBlock) -> None:
        """Update heading context from a heading block."""
        self.heading_path = list(block.heading_path or [])
        self.heading_level = block.heading_level

    # -----------------------------------------------------
    # Per-type chunkers
    # -----------------------------------------------------

    def _chunk_prose(
        self, block: DocumentBlock, document_ir: DocumentIR
    ) -> list[DocumentChunk]:
        segments = self.prose_chunker.chunk(block.content)
        return [
            self._build_document_chunk(
                document_ir,
                block,
                ChunkType.PROSE,
                segment.text,
                segment.token_count,
                structure=None,
            )
            for segment in segments
        ]

    def _chunk_table(
        self, block: DocumentBlock, document_ir: DocumentIR
    ) -> list[DocumentChunk]:
        structured = block.structured_data
        if not isinstance(structured, TableData):
            self.stats["blocks_skipped"] += 1
            return []

        headers = structured.headers
        rows = [
            {
                "row_index": row.row_index,
                "cells": [
                    {
                        "column_index": idx,
                        "value": cell,
                    }
                    for idx, cell in enumerate(row.cells)
                ],
            }
            for row in structured.rows
        ]

        segments = self.table_chunker.chunk(
            structured.table_id or block.block_id,
            headers,
            rows,
        )

        return [
            self._build_document_chunk(
                document_ir,
                block,
                ChunkType.TABLE,
                segment.text,
                segment.token_count,
                structure=self._build_table_payload(structured),
            )
            for segment in segments
        ]

    def _chunk_form(
        self, block: DocumentBlock, document_ir: DocumentIR
    ) -> list[DocumentChunk]:
        structured = block.structured_data
        if not isinstance(structured, FormData):
            self.stats["blocks_skipped"] += 1
            return []

        fields = [
            {
                "label": f.label,
                "value": f.value,
                "value_status": f.value_status,
                "raw_text": f.raw_text or "",
            }
            for f in structured.fields
        ]

        segments = self.form_chunker.chunk(
            structured.form_id or block.block_id,
            fields,
            structured.title,
        )

        return [
            self._build_document_chunk(
                document_ir,
                block,
                ChunkType.FORM,
                segment.text,
                segment.token_count,
                structure=self._build_form_payload(structured),
            )
            for segment in segments
        ]

    def _chunk_list(
        self, block: DocumentBlock, document_ir: DocumentIR
    ) -> list[DocumentChunk]:
        structured = block.structured_data
        if not isinstance(structured, ListData):
            self.stats["blocks_skipped"] += 1
            return []

        segments = self.list_chunker.chunk(
            block.block_id,
            structured.items,
        )

        return [
            self._build_document_chunk(
                document_ir,
                block,
                ChunkType.LIST,
                segment.text,
                segment.token_count,
                structure=self._build_list_payload(structured),
            )
            for segment in segments
        ]

    # -----------------------------------------------------
    # DocumentChunk construction
    # -----------------------------------------------------

    def _build_document_chunk(
        self,
        document_ir: DocumentIR,
        block: DocumentBlock,
        chunk_type: ChunkType,
        content_text: str,
        token_count: int,
        structure: StructuredPayload | None = None,
    ) -> DocumentChunk:
        chunk_id = self._deterministic_chunk_id(
            document_ir.document_id, block.block_id, content_text
        )

        content = ChunkContent(
            original_content=content_text,
            embedding_text=content_text,
            content_hash=None,
            token_count=token_count,
        )

        context = ChunkContext(
            heading_path=list(self.heading_path),
            parent_chunk_id=None,
            child_chunk_ids=[],
            preceding_context=None,
            following_context=None,
        )

        provenance = Provenance(
            source_file=document_ir.source_file,
            page_start=block.page,
            page_end=block.page,
            block_ids=[block.block_id],
            element_ids=([block.element_id] if block.element_id else []),
            coordinates=(
                SourceCoordinates(
                    points=block.coordinates.get("points", [])  # type: ignore[arg-type]
                    if block.coordinates and isinstance(block.coordinates, dict)
                    else [],
                    system=block.coordinates.get("system")  # type: ignore[union-attr]
                    if block.coordinates and isinstance(block.coordinates, dict)
                    else None,
                )
                if block.coordinates
                else None
            ),
            extraction_method="unstructured",
        )

        return DocumentChunk(
            schema_version=SchemaVersion.V1,
            chunk_id=chunk_id,
            document_id=document_ir.document_id,
            chunk_type=chunk_type,
            content=content,
            context=context,
            provenance=provenance,
            structure=structure,
            metadata=ChunkMetadata(
                source_type=SourceType.PDF,
            ),
        )

    # -----------------------------------------------------
    # Structured payload builders
    # -----------------------------------------------------

    @staticmethod
    def _build_table_payload(table_data: TableData) -> StructuredPayload:
        rows = [
            TableRow(
                row_index=row.row_index,
                cells=[
                    TableCell(
                        column_index=idx,
                        value=cell,
                    )
                    for idx, cell in enumerate(row.cells)
                ],
            )
            for row in table_data.rows
        ]
        return StructuredPayload(
            table=TablePayload(
                table_id=table_data.table_id,
                headers=table_data.headers,
                rows=rows,
                source_format=table_data.source_format,
            )
        )

    @staticmethod
    def _build_form_payload(form_data: FormData) -> StructuredPayload:
        fields = [
            FormField(
                label=f.label,
                value=f.value,
                value_status=FieldValueStatus(f.value_status)
                if f.value_status
                else FieldValueStatus.PRESENT,
                field_type=f.field_type,
                confidence=f.confidence,
                raw_text=f.raw_text,
                source_block_id=f.source_block_id,
                source_page=f.source_page,
                coordinates=(
                    SourceCoordinates(
                        points=f.coordinates.get("points", [])  # type: ignore[arg-type]
                        if f.coordinates and isinstance(f.coordinates, dict)
                        else [],
                        system=f.coordinates.get("system")  # type: ignore[union-attr]
                        if f.coordinates and isinstance(f.coordinates, dict)
                        else None,
                    )
                    if f.coordinates
                    else None
                ),
            )
            for f in form_data.fields
        ]
        return StructuredPayload(
            form=FormPayload(
                form_id=form_data.form_id,
                title=form_data.title,
                fields=fields,
                extraction_status=form_data.extraction_status,
            )
        )

    @staticmethod
    def _build_list_payload(list_data: ListData) -> StructuredPayload:
        items = [
            ListItem(
                text=item.text,
                level=item.level,
                children=[
                    ListItem(text=child.text, level=child.level)
                    for child in item.children
                ],
            )
            for item in list_data.items
        ]
        return StructuredPayload(
            list_data=ListPayload(items=items)
        )

    # -----------------------------------------------------
    # Helpers
    # -----------------------------------------------------

    @staticmethod
    def _deterministic_chunk_id(
        document_id: str, block_id: str, content_text: str
    ) -> str:
        content_hash = hashlib.sha256(
            content_text.encode("utf-8")
        ).hexdigest()[:16]
        return f"{document_id}:{block_id}:{content_hash}"

    def get_stats(self) -> dict[str, Any]:
        return dict(self.stats)
