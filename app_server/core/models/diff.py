from pydantic import BaseModel, Field
from typing import Optional, Literal
from datetime import datetime

class DiffPatch(BaseModel):
    id: str
    task_id: str
    step_id: Optional[str] = None
    file_path: str
    original_code_snippet: Optional[str] = None
    modified_code_snippet: Optional[str] = None
    unified_diff: str
    sandbox_status: Literal["pending", "passed", "failed", "skipped"] = "pending"
    sandbox_output: Optional[str] = None
    retry_count: int = 0
    review_status: Literal["pending", "approved", "rejected"] = "pending"
    reviewer_comment: Optional[str] = None
    created_at: Optional[datetime] = None

class DiffReviewAction(BaseModel):
    action: Literal["approve", "reject"]
    comment: Optional[str] = None
