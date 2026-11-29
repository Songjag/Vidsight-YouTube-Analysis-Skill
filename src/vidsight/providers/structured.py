"""The opt-in structured video answer contract, validated without echoing input."""
import json
from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .base import ProviderResponseError, VisionRequest


class TimelinePoint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    point: str = Field(min_length=1)

    @model_validator(mode="after")
    def valid_range(self):
        if self.end < self.start:
            raise ValueError("end precedes start")
        return self


class StructuredAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    summary: str
    timeline_points: list[TimelinePoint]
    answer: str


SCHEMA_INSTRUCTION = (
    "\nReturn only a JSON object matching this schema. Use seconds from the original video. "
    + json.dumps(StructuredAnalysis.model_json_schema(), separators=(",", ":"))
)


def structured_request(request: VisionRequest) -> VisionRequest:
    prompt = request.system_prompt or ""
    if not prompt.endswith(SCHEMA_INSTRUCTION):
        prompt += SCHEMA_INSTRUCTION
    return replace(request, system_prompt=prompt,
                   response_format="json_object")


def validate_analysis(text: str, provider: str) -> dict:
    try:
        return StructuredAnalysis.model_validate_json(text).model_dump(mode="json")
    except ValidationError:
        raise ProviderResponseError(f"{provider}: response does not match structured analysis schema; "
                                    "check model JSON support and output token limit") from None
