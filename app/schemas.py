"""
Pydantic schemas for request/response validation.

These models define the shape of data flowing between
the frontend and backend. FastAPI uses them for automatic
validation and documentation.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Health / Status
# ---------------------------------------------------------------------------

class HealthResponse(BaseModel):
    """Response from the /api/health endpoint."""
    status: str = "ok"
    api_reachable: bool = False
    model_available: bool = False
    model_name: str = ""
    error: str | None = None


# ---------------------------------------------------------------------------
# Practical Studio (Milestone 2 — schema defined early for consistency)
# ---------------------------------------------------------------------------

class PracticalGenerateRequest(BaseModel):
    """Request to generate practical content."""
    subject: str = Field(..., min_length=1, max_length=200)
    practical_number: str | None = Field(None, max_length=20)
    title: str = Field(..., min_length=1, max_length=500)
    question: str = Field(..., min_length=1, max_length=5000)
    language: str | None = Field(None, max_length=50)
    sections: list[str] = Field(..., min_length=1)
    answer_length: str = Field(default="medium")  # short, medium, detailed
    additional_instructions: str | None = Field(None, max_length=2000)


class PracticalSectionRegenRequest(BaseModel):
    """Request to regenerate a single section."""
    section_key: str = Field(..., min_length=1)
    subject: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)
    language: str | None = None
    existing_sections: dict[str, str] = Field(default_factory=dict)
    additional_instructions: str | None = None


class PracticalSaveRequest(BaseModel):
    """Request to save a practical to the database."""
    subject: str = Field(..., min_length=1, max_length=200)
    practical_number: str | None = Field(None, max_length=20)
    title: str = Field(..., min_length=1, max_length=500)
    question: str = Field(..., min_length=1, max_length=5000)
    language: str | None = Field(None, max_length=50)
    sections: dict[str, str] = Field(default_factory=dict)


class BatchDeleteRequest(BaseModel):
    """Request to batch delete practicals."""
    ids: list[int] = Field(..., min_length=1)


class PracticalResponse(BaseModel):
    """A saved practical returned from the API."""
    id: int
    subject: str
    practical_number: str | None
    title: str
    question: str
    language: str | None
    sections: dict[str, str]
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# Code Lab (Milestone 3)
# ---------------------------------------------------------------------------

class CodeLabRequest(BaseModel):
    """Request for code analysis, explanation, debugging, or trace."""
    code: str = Field(..., min_length=1, max_length=20000)
    language: str = Field(default="python", max_length=50)
    mode: str = Field(..., pattern=r"^(explain|dryrun|debug|optimize|viva)$")
    sample_input: str | None = Field(None, max_length=2000)
    error_message: str | None = Field(None, max_length=2000)
    expected_behavior: str | None = Field(None, max_length=2000)
    additional_notes: str | None = Field(None, max_length=2000)


class CodeSnippetCreate(BaseModel):
    """Request to save a code snippet."""
    title: str = Field(..., min_length=1, max_length=300)
    language: str = Field(default="python", max_length=50)
    code: str = Field(..., min_length=1, max_length=20000)
    notes: str | None = Field(None, max_length=5000)


class CodeSnippetResponse(BaseModel):
    """Saved code snippet representation."""
    id: int
    title: str
    language: str
    code: str
    notes: str | None = None
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# Viva Arena (Milestone 4)
# ---------------------------------------------------------------------------

VivaDifficulty = Literal["beginner", "intermediate", "advanced", "mixed"]
VivaCategory = Literal[
    "conceptual",
    "implementation",
    "code",
    "output_prediction",
    "debugging",
    "application",
    "tricky",
]


class VivaSessionCreateRequest(BaseModel):
    """Request to create and generate a new Viva Arena examination session."""
    practical_id: int | None = Field(None, ge=1)
    custom_subject: str | None = Field(None, max_length=200)
    custom_topic: str | None = Field(None, max_length=500)
    custom_context: str | None = Field(None, max_length=4000)
    difficulty: VivaDifficulty = "mixed"
    categories: list[VivaCategory] = Field(..., min_length=1, max_length=7)
    question_count: int = Field(default=5)

    @field_validator("question_count")
    @classmethod
    def validate_question_count(cls, value: int) -> int:
        if value not in (5, 10, 15, 20):
            raise ValueError("question_count must be one of 5, 10, 15, or 20")
        return value

    @field_validator("categories")
    @classmethod
    def deduplicate_categories(cls, value: list[VivaCategory]) -> list[VivaCategory]:
        seen: list[VivaCategory] = []
        for item in value:
            if item not in seen:
                seen.append(item)
        return seen

    @model_validator(mode="after")
    def validate_source_selection(self):
        if self.practical_id is None:
            topic = (self.custom_topic or "").strip()
            if not topic:
                raise ValueError("Select a practical or enter a custom topic.")
            self.custom_topic = topic
            subj = (self.custom_subject or "").strip()
            self.custom_subject = subj or "General Engineering Lab"
            if self.custom_context is not None:
                self.custom_context = self.custom_context.strip() or None
        return self


class VivaAnswerSubmitRequest(BaseModel):
    """Submit a student's answer for AI evaluation."""
    answer: str = Field(..., min_length=1, max_length=8000)

    @field_validator("answer")
    @classmethod
    def strip_and_require_answer(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Answer cannot be empty.")
        return cleaned


class VivaProgressUpdateRequest(BaseModel):
    """Persist current question index when navigating within a session."""
    current_question_index: int = Field(..., ge=0)
