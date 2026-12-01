from typing import Literal

from pydantic import BaseModel, Field


class ProviderConfig(BaseModel):
    slot: Literal["A"] = "A"
    provider: str
    model: str = ""
    base_url: str = ""
    temperature: float | None = Field(default=None, ge=0, le=2)
    output_tokens: int = Field(default=4000, ge=64, le=128000)
    timeout: int = Field(default=90, ge=5, le=600)
    input_per_million: float | None = Field(default=None, ge=0)
    output_per_million: float | None = Field(default=None, ge=0)
    organization: str = ""
    requests_per_minute: int = Field(default=0, ge=0, le=100000)
    tokens_per_minute: int = Field(default=0, ge=0, le=100000000)
    tokens_per_day: int = Field(default=0, ge=0, le=1000000000)
    context_window: int = Field(default=0, ge=0, le=2000000)


class Usage(BaseModel):
    input: int = Field(0, ge=0)
    output: int = Field(0, ge=0)
    reasoning: int | None = Field(default=None, ge=0)

    @property
    def total(self) -> int:
        return self.input + self.output


class Source(BaseModel):
    title: str
    url: str
    excerpt: str = ""
    page_text: str = ""
    retrieved_at: str
    published_at: str = ""
    status: Literal["retrieved", "provider-grounded", "user-supplied"] = "retrieved"


class Reply(BaseModel):
    text: str
    usage: Usage = Field(default_factory=Usage)
    sources: list[Source] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    finish_reason: str | None = None
    http_status: int | None = None


class Fact(BaseModel):
    category: Literal["Education", "Experience", "Research", "Achievement", "Skill", "Background"]
    text: str = Field(min_length=1, max_length=1500)
    excerpt: str = Field(min_length=1, max_length=2000)


class FactList(BaseModel):
    facts: list[Fact]
