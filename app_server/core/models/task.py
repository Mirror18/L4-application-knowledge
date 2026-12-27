from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, Literal, List
from datetime import datetime
from app_server.core.models.evidence import EvidenceItem, Citation

class TaskCreate(BaseModel):
    app_type: Literal["research", "coding", "rag"]
    title: str
    input_params: Dict[str, Any] = Field(default_factory=dict)
    trace_id: Optional[str] = None

class TaskStepEvent(BaseModel):
    task_id: str
    step_id: str
    parent_step_id: Optional[str] = None
    step_index: int
    step_name: str
    step_type: str
    status: Literal["pending", "running", "waiting_approval", "completed", "failed"]
    input_payload: Dict[str, Any] = Field(default_factory=dict)
    output_payload: Dict[str, Any] = Field(default_factory=dict)
    tokens_used: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0

class TaskRead(BaseModel):
    id: str
    app_type: str
    title: str
    status: str
    input_params: Dict[str, Any]
    output_result: Optional[str] = None
    total_tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost_usd: float = 0.0
    latency_ms: int = 0
    trace_id: str
    span_id: Optional[str] = None
    l3_run_id: Optional[str] = None
    error_message: Optional[str] = None
    degraded: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    completed_at: Optional[datetime] = None
    citations: List[Citation] = Field(default_factory=list)
