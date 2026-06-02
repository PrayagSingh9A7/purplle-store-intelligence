from pydantic import BaseModel
from typing import Optional, Dict, List, Any


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    events_processed: int
    videos_processed: int


class MetricsResponse(BaseModel):
    total_entries: int
    total_exits: int
    total_purchases: int
    conversion_rate: float
    avg_dwell_seconds: float
    zone_visit_counts: Dict[str, int]
    period: Dict[str, Optional[str]]


class FunnelStage(BaseModel):
    stage: str
    count: int
    drop_pct: float


class FunnelResponse(BaseModel):
    funnel: List[FunnelStage]
    overall_conversion: str


class Anomaly(BaseModel):
    type: str
    severity: str
    description: str
    timestamp: str
    person_id: Optional[str] = None
    dwell_seconds: Optional[int] = None
    count: Optional[int] = None


class AnomalyResponse(BaseModel):
    anomalies: List[Anomaly]
    total: int
