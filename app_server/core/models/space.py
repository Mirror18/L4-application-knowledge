from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, Literal
from datetime import datetime

class SpaceCreate(BaseModel):
    id: Optional[str] = None
    name: str
    space_type: Literal["document", "code_repo", "web_snapshot"]
    description: Optional[str] = None
    tenant_id: str = "default"
    is_public: bool = False
    config: Dict[str, Any] = Field(default_factory=dict)

class SpaceRead(BaseModel):
    id: str
    name: str
    space_type: str
    description: Optional[str] = None
    tenant_id: str
    is_public: bool
    config: Dict[str, Any]
    created_at: datetime
    updated_at: datetime
