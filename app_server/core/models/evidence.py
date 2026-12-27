from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, Literal
from datetime import datetime

class EvidenceItem(BaseModel):
    id: str = Field(description="证据ID, 如 ev_xxx")
    space_id: Optional[str] = None
    artifact_id: Optional[str] = None
    chunk_id: Optional[str] = None
    source_type: Literal["web_url", "code_file", "doc_chunk"]
    uri: str = Field(description="来源路径或URL")
    title: str = Field(description="标题或文件名")
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    snippet: str = Field(description="不可篡改原文快照")
    confidence: float = 1.0
    created_at: Optional[datetime] = None

class Citation(BaseModel):
    id: str
    task_id: str
    evidence_id: str
    citation_index: int
    claim_text: Optional[str] = None
    is_verified: bool = True
    claim_supported: Optional[bool] = None
    entailment: Optional[dict[str, Any]] = None
    evidence: Optional[EvidenceItem] = None
