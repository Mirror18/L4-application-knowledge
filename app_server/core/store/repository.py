"""仓储兼容入口：实现已按聚合拆分到同目录各模块，本文件仅做 re-export。"""

from __future__ import annotations

from app_server.core.store.artifact_repository import ArtifactRepository
from app_server.core.store.evidence_repository import EvidenceRepository
from app_server.core.store.mappers import (
    _apply_entailment,
    _decode_arg,
    _decode_typed,
    _encode_arg,
    _stringify,
    citation_entailment_view,
    citation_to_model,
    evidence_to_item,
    patch_to_model,
    space_config_view,
    space_to_read,
    task_degraded_view,
    task_input_params_view,
    task_step_to_event,
    task_to_read,
)
from app_server.core.store.repositories import Repositories
from app_server.core.store.space_repository import SpaceRepository
from app_server.core.store.task_repository import TaskRepository

__all__ = [
    "Repositories",
    "SpaceRepository",
    "ArtifactRepository",
    "EvidenceRepository",
    "TaskRepository",
    "space_config_view",
    "space_to_read",
    "evidence_to_item",
    "citation_entailment_view",
    "citation_to_model",
    "task_step_to_event",
    "task_input_params_view",
    "task_degraded_view",
    "task_to_read",
    "patch_to_model",
]
