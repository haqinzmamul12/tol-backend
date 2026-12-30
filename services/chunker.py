"""Universal chunking service for Docling-parsed PDF pages.

Chunking strategy:
- Tables: kept as one chunk (never split mid-table)
- Text blocks: recursive character split (~1000-1500 chars, ~150 overlap)
- Pictures / Formulas: small metadata chunks
- Headers / Footers: optional, chunked separately
- Minimum chunk size: ~50 chars (noise discarded)
"""
from __future__ import annotations

import re
import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# Chunking constants
CHUNK_SIZE = 1200      # target characters per chunk
CHUNK_OVERLAP = 150    # overlap between consecutive text chunks
MIN_CHUNK_SIZE = 50    # discard chunks smaller than this


@dataclass
class Chunk:
    """A single chunk produced from a page."""
    page_number: int
    chunk_index: int
    chunk_type: str   # "text", "table", "picture", "formula", "header", "footer"
    chunk_text: str
    char_count: int
    element_bbox: Optional[str] = None


class UniversalChunker:
    """Chunks Docling page content according to element type."""

    def __init__(self, chunk_size: int = CHUNK_SIZE, chunk_overlap: int = CHUNK_OVERLAP, min_chunk_size: int = MIN_CHUNK_SIZE):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.min_chunk_size = min_chunk_size

    def chunk_page(self, page_number: int, text_content: str, elements: list) -> list[Chunk]:
        """
        Chunk a single page's content.

        Tables are kept whole. Text is recursively split. Pictures/formulas
        become small metadata chunks.
        """
        chunks: list[Chunk] = []
        index = 0

        for element in elements:
            elem_type = element.get("type", "text").lower()
            elem_text = element.get("text", "") or ""
            bbox = element.get("bbox")

            if not elem_text or len(elem_text.strip()) < self.min_chunk_size:
                continue

            # Map Docling element types to our chunk types
            chunk_type = self._map_element_type(elem_type)

            if chunk_type == "table":
                # Keep entire table as one chunk
                if len(elem_text) >= self.min_chunk_size:
                    chunks.append(Chunk(
                        page_number=page_number,
                        chunk_index=index,
                        chunk_type="table",
                        chunk_text=elem_text.strip(),
                        char_count=len(elem_text),
                        element_bbox=str(bbox) if bbox else None,
                    ))
                    index += 1

            elif chunk_type in ("picture", "formula"):
                # Small metadata chunk — caption + type
                chunks.append(Chunk(
                    page_number=page_number,
                    chunk_index=index,
                    chunk_type=chunk_type,
                    chunk_text=elem_text.strip(),
                    char_count=len(elem_text),
                    element_bbox=str(bbox) if bbox else None,
                ))
                index += 1

            else:
                # Text — recursive character split
                text_chunks = self._split_text(elem_text)
                for tc in text_chunks:
                    if len(tc) >= self.min_chunk_size:
                        chunks.append(Chunk(
                            page_number=page_number,
                            chunk_index=index,
                            chunk_type="text",
                            chunk_text=tc,
                            char_count=len(tc),
                            element_bbox=str(bbox) if bbox else None,
                        ))
                        index += 1

        return chunks

    def _map_element_type(self, elem_type: str) -> str:
        """Map Docling element type names to our chunk types."""
        t = elem_type.lower()
        if "table" in t:
            return "table"
        if "picture" in t or "image" in t:
            return "picture"
        if "formula" in t or "equation" in t:
            return "formula"
        if "header" in t:
            return "header"
        if "footer" in t:
            return "footer"
        return "text"

    def _split_text(self, text: str) -> list[str]:
        """Recursively split text into chunks of ~chunk_size with overlap."""
        if len(text) <= self.chunk_size:
            return [text]

        # Try splitting on paragraphs first
        paragraphs = re.split(r'\n\s*\n', text)
        if len(paragraphs) > 1:
            return self._merge_paragraphs(paragraphs)

        # Fall back to sentence splitting
        sentences = re.split(r'(?<=[.!?])\s+', text)
        if len(sentences) > 1:
            return self._merge_sentences(sentences)

        # Last resort: hard character split
        return self._hard_split(text)

    def _merge_paragraphs(self, paragraphs: list[str]) -> list[str]:
        """Merge paragraphs into chunks respecting chunk_size and overlap."""
        chunks = []
        current = ""

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue

            if len(current) + len(para) + 1 <= self.chunk_size:
                current = (current + "\n\n" + para).strip() if current else para
            else:
                if current:
                    chunks.append(current)
                # Start new chunk with overlap from previous
                overlap = self._get_overlap(current)
                current = (overlap + "\n\n" + para).strip() if overlap else para

        if current:
            chunks.append(current)

        return chunks

    def _merge_sentences(self, sentences: list[str]) -> list[str]:
        """Merge sentences into chunks respecting chunk_size and overlap."""
        chunks = []
        current = ""

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue

            if len(current) + len(sentence) + 1 <= self.chunk_size:
                current = (current + " " + sentence).strip() if current else sentence
            else:
                if current:
                    chunks.append(current)
                overlap = self._get_overlap(current)
                current = (overlap + " " + sentence).strip() if overlap else sentence

        if current:
            chunks.append(current)

        return chunks

    def _hard_split(self, text: str) -> list[str]:
        """Hard character-level split as last resort."""
        chunks = []
        start = 0
        while start < len(text):
            end = start + self.chunk_size
            chunks.append(text[start:end])
            start = end - self.chunk_overlap if end < len(text) else end
        return chunks

    def _get_overlap(self, text: str) -> str:
        """Get the last chunk_overlap characters of text for overlap."""
        if len(text) <= self.chunk_overlap:
            return text
        return text[-self.chunk_overlap:]


# Singleton instance
universal_chunker = UniversalChunker()