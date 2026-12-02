from typing import Literal

from pydantic import BaseModel, Field


class IncidentTimelineItem(BaseModel):
    time: str
    event: str
    source: str
    alert_id: str | None = None


class CorrelatedIncidentResponse(BaseModel):
    id: str
    title: str
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    status: Literal["NEW", "TRIAGED", "INVESTIGATING", "CONTAINMENT", "RESOLVED"]
    affected_asset: str
    source_ip: str
    destination_ip: str
    opened_at: str
    confidence: float
    summary: str
    mitre_techniques: list[str] = Field(default_factory=list)
    detection_ids: list[str] = Field(default_factory=list)
    timeline: list[IncidentTimelineItem] = Field(default_factory=list)
    provenance: Literal["DERIVED"] = "DERIVED"


class InvestigateRequest(BaseModel):
    target_ip: str = Field(min_length=3, max_length=45)


class InvestigationReportResponse(BaseModel):
    target_ip: str
    asset_name: str | None = None
    risk_score: int
    risk_category: Literal["Critical", "High", "Medium", "Low"]
    risk_explanation: str
    decision: str
    decision_rationale: str
    confirmed_facts: list[str] = Field(default_factory=list)
    strongly_supported_hypotheses: list[str] = Field(default_factory=list)
    unverified_possibilities: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    cited_alert_ids: list[str] = Field(default_factory=list)
    generated_at: str
    provenance: Literal["DERIVED"] = "DERIVED"


class CopilotQueryRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class CopilotAnswerResponse(BaseModel):
    question: str
    answer: str
    citations: list[str] = Field(default_factory=list)
    data_available: bool
    provenance: Literal["DERIVED"] = "DERIVED"


class SOCOverviewResponse(BaseModel):
    monitored_assets: int
    active_alerts: int
    critical_incidents: int
    high_risk_assets: int
    total_incidents: int
    operational_status: Literal["ACTIVE", "STANDBY"]
    provenance: Literal["DERIVED"] = "DERIVED"


class IncidentTriageRequest(BaseModel):
    detection_ids: list[str] = Field(min_length=1, max_length=200)
    action: Literal["acknowledge", "resolve", "reopen", "request_containment"]


class IncidentTriageResponse(BaseModel):
    updated_alerts: int
    resulting_status: Literal["NEW", "TRIAGED", "INVESTIGATING", "CONTAINMENT", "RESOLVED"]
    message: str
    provenance: Literal["OBSERVED"] = "OBSERVED"
