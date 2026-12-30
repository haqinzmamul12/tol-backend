
"""Canonical, database-independent schema for document retrieval chunks."""

from enum import Enum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


class SchemaVersion(str, Enum):
    V1 = "1.0"


class ChunkType(str, Enum):
    PROSE = "prose"
    TABLE = "table"
    FORM = "form"
    LIST = "list"
    WARNING = "warning"
    NOTE = "note"
    CODE = "code"
    IMAGE = "image"
    MIXED = "mixed"


class SourceType(str, Enum):
    PDF = "pdf"
    DOCX = "docx"
    DOC = "doc"
    HTML = "html"
    MARKDOWN = "markdown"
    TXT = "txt"
    PPTX = "pptx"
    XLSX = "xlsx"
    OTHER = "other"


class FieldValueStatus(str, Enum):
    PRESENT = "present"
    NOT_PROVIDED = "not_provided"
    ILLEGIBLE = "illegible"
    NOT_EXTRACTED = "not_extracted"
    UNCERTAIN = "uncertain"


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        use_enum_values=True,
    )


class DocumentReference(BaseSchema):
    document_id: str
    title: str | None = None
    source_file: str | None = None
    source_type: SourceType = SourceType.OTHER
    version: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceCoordinates(BaseSchema):
    points: list[list[float]] = Field(default_factory=list)
    system: str | None = None
    layout_width: float | None = None
    layout_height: float | None = None


class Provenance(BaseSchema):
    source_file: str | None = None
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    block_ids: list[str] = Field(default_factory=list)
    element_ids: list[str] = Field(default_factory=list)
    coordinates: SourceCoordinates | None = None
    extraction_method: str | None = None

    @model_validator(mode="after")
    def validate_page_range(self):
        if (
            self.page_start is not None
            and self.page_end is not None
            and self.page_end < self.page_start
        ):
            raise ValueError("page_end cannot be before page_start")
        return self


class ChunkContent(BaseSchema):
    # Faithful source representation.
    original_content: str

    # Context-enriched text intended for embedding.
    embedding_text: str

    content_hash: str | None = None
    token_count: int | None = Field(default=None, ge=0)


class ChunkContext(BaseSchema):
    heading_path: list[str] = Field(default_factory=list)
    parent_chunk_id: str | None = None
    child_chunk_ids: list[str] = Field(default_factory=list)
    preceding_context: str | None = None
    following_context: str | None = None


class TableCell(BaseSchema):
    column_index: int = Field(ge=0)
    value: str | None = None
    coordinates: SourceCoordinates | None = None


class TableRow(BaseSchema):
    row_index: int = Field(ge=0)
    cells: list[TableCell] = Field(min_length=1)


class TablePayload(BaseSchema):
    table_id: str | None = None
    headers: list[str] = Field(min_length=1)
    rows: list[TableRow] = Field(min_length=1)
    source_format: str | None = None

    @model_validator(mode="after")
    def validate_table_cells(self):
        column_count = len(self.headers)

        for row in self.rows:
            indexes = [cell.column_index for cell in row.cells]

            if len(indexes) != len(set(indexes)):
                raise ValueError(
                    f"Duplicate column index in row {row.row_index}"
                )

            if any(index >= column_count for index in indexes):
                raise ValueError(
                    f"Cell column index exceeds header count in row "
                    f"{row.row_index}"
                )

        return self


class FormField(BaseSchema):
    label: str
    value: str | None = None
    value_status: FieldValueStatus = FieldValueStatus.PRESENT
    field_type: str | None = None

    # Optional: populate only when the extractor supplies a score.
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    # Preserve OCR output separately when normalization is performed.
    raw_text: str | None = None

    source_block_id: str | None = None
    source_page: int | None = Field(default=None, ge=1)
    coordinates: SourceCoordinates | None = None

    @model_validator(mode="after")
    def validate_value_status(self):
        if self.value_status == FieldValueStatus.PRESENT:
            if self.value is None:
                raise ValueError(
                    "A present form field must have a value"
                )

        if self.value_status != FieldValueStatus.PRESENT:
            if self.value is not None:
                raise ValueError(
                    "Non-present form fields must use value=None"
                )

        return self


class FormPayload(BaseSchema):
    form_id: str | None = None
    title: str | None = None
    fields: list[FormField] = Field(min_length=1)
    extraction_status: str | None = None


class ListItem(BaseSchema):
    text: str
    level: int = Field(default=0, ge=0)
    children: list["ListItem"] = Field(default_factory=list)


class ListPayload(BaseSchema):
    items: list[ListItem] = Field(min_length=1)


class StructuredPayload(BaseSchema):
    table: TablePayload | None = None
    form: FormPayload | None = None
    list_data: ListPayload | None = None
    additional_data: dict[str, Any] = Field(default_factory=dict)


class ChunkMetadata(BaseSchema):
    source_type: SourceType = SourceType.OTHER
    language: str | None = None
    tags: list[str] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)


class DocumentChunk(BaseSchema):
    schema_version: SchemaVersion = SchemaVersion.V1

    chunk_id: str
    document_id: str
    chunk_type: ChunkType

    is_parent: bool = False
    content: ChunkContent
    context: ChunkContext = Field(default_factory=ChunkContext)
    provenance: Provenance
    structure: StructuredPayload | None = None
    metadata: ChunkMetadata = Field(default_factory=ChunkMetadata)
    sequence: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_structure_matches_chunk_type(self):
        if self.chunk_type == ChunkType.TABLE:
            if self.structure is None or self.structure.table is None:
                raise ValueError(
                    "Table chunks require structure.table"
                )

        if self.chunk_type == ChunkType.FORM:
            if self.structure is None or self.structure.form is None:
                raise ValueError(
                    "Form chunks require structure.form"
                )

        if self.chunk_type == ChunkType.LIST:
            if (
                self.structure is None
                or self.structure.list_data is None
            ):
                raise ValueError(
                    "List chunks require structure.list_data"
                )

        return self
