from __future__ import annotations

from pydantic import BaseModel


class ExportIncidencesRequest(BaseModel):
    incidences: list[dict]


class ExportReportRequest(BaseModel):
    text: str
    filename: str | None = None
