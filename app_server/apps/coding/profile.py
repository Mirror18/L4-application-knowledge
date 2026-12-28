"""Coding Agent Profile：代码检索 → 生成 Unified Diff → 沙箱测试反馈闭环 → 人工审批。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app_server.apps.coding.diff_utils import write_file_safely
from app_server.apps.coding.patcher import PatchGenerator
from app_server.apps.coding.sandbox_runner import build_sandbox
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.ids import new_id
from app_server.core.orchestrator.runtime import Runtime
from app_server.core.orchestrator.task_manager import ProfileResult


def normalize_explicit_path(workdir: str | None, raw_path: str) -> str:
    """把显式指定的文件路径规范化为相对 workdir（或代码空间）的安全相对路径。

    - 提供 workdir 时，允许绝对路径（必须落在 workdir 内），统一转为相对路径；
    - 未提供 workdir 时，只允许相对路径，且拒绝 `..` 上跳；
    - 越界 / 空路径抛 `ValueError`，供路由层提前返回 400。
    """
    path = str(raw_path or "").strip()
    if not path:
        raise ValueError("files 中存在空路径")
    candidate = Path(path)
    if workdir:
        root = Path(workdir).resolve()
        target = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
        try:
            relative = target.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"文件路径必须位于 workdir 内: {raw_path}") from exc
        if not relative.parts or relative.as_posix() in (".", ""):
            raise ValueError(f"文件路径无效: {raw_path}")
        return relative.as_posix()
    if candidate.is_absolute():
        raise ValueError(f"未提供 workdir 时 files 必须为代码空间内的相对路径: {raw_path}")
    if ".." in candidate.parts:
        raise ValueError(f"文件路径不允许包含 '..': {raw_path}")
    return candidate.as_posix()


class CodingProfile:
    """Coding Agent Profile（含沙箱自我修正闭环与人工审批挂起）。"""

    name = "coding"

    def __init__(
        self,
        *,
        space_engine: Any,
        settings: Any,
        sandbox: Any | None = None,
        patcher: PatchGenerator | None = None,
    ) -> None:
        self.space_engine = space_engine
        self.settings = settings
        self.sandbox = sandbox
        self.patcher = patcher or PatchGenerator()

    def _resolve_sandbox(self, runtime: Runtime):
        if self.sandbox is not None:
            return self.sandbox
        return build_sandbox(self.settings, l2_client=runtime.clients.l2)

    async def _select_files(
        self,
        runtime: Runtime,
        *,
        space_ids: list[str],
        instruction: str,
        explicit_files: list[str],
        top_k: int,
        workdir: str | None = None,
    ) -> list[dict[str, Any]]:
        """检索需要修改的代码文件，并把命中切片作为证据加入证据池。"""
        if explicit_files:
            files: list[dict[str, Any]] = []
            for raw_path in explicit_files:
                path = normalize_explicit_path(workdir, str(raw_path))
                content = await self._read_file(space_ids, path)
                if content is None and workdir:
                    content = self._read_local_file(workdir, path)
                if content is None:
                    raise ValueError(
                        f"找不到文件内容: {path}"
                        "（请先导入代码空间，或提供包含该文件的 workdir）"
                    )
                files.append({"path": path, "content": content, "score": 1.0})
            return files
        if not space_ids:
            return []
        hits = await self.space_engine.search(space_ids, instruction, top_k=top_k)
        runtime.add_retrieved(hits)
        files: list[dict[str, Any]] = []
        seen: set[str] = set()
        for hit in hits:
            if hit.uri in seen:
                continue
            seen.add(hit.uri)
            content = await self._read_file([hit.space_id], hit.uri)
            if content is None:
                content = hit.content
            files.append({"path": hit.uri, "content": content, "score": hit.score})
        return files

    @staticmethod
    def _read_local_file(workdir: str, path: str) -> str | None:
        """从 workdir 安全读取文件（禁止越出 workdir）。"""
        root = Path(workdir).resolve()
        target = (root / path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return None
        if not target.is_file():
            return None
        try:
            return target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    async def _read_file(self, space_ids: list[str], path: str) -> str | None:
        """从代码空间读取文件全文（按 artifact.uri 匹配）。"""
        from app_server.core.store.repository import Repositories

        async with self.space_engine.database.session() as session:
            repos = Repositories(session)
            for space_id in space_ids:
                artifact = await repos.artifacts.find_artifact_by_uri(space_id, path)
                if artifact is not None and artifact.raw_content is not None:
                    return artifact.raw_content
        return None

    async def run(self, runtime: Runtime) -> ProfileResult:
        params = runtime.context.input_params
        instruction = str(params.get("instruction") or params.get("task") or "").strip()
        if not instruction:
            raise ValueError("Coding 任务需要 input_params.instruction")
        space_ids = list(params.get("space_ids") or [])
        explicit_files = list(params.get("files") or [])
        top_k = int(params.get("top_k") or 3)
        workdir = params.get("workdir")
        if workdir and not Path(str(workdir)).is_dir():
            raise ValueError(f"workdir 不存在或不是目录: {workdir}")
        max_fix_rounds = int(params.get("max_fix_rounds") or 2)
        test_command = params.get("test_command")
        require_approval = bool(params.get("require_approval", True))

        # 步骤 1：代码检索与定位
        async with runtime.step(
            "代码检索", "retrieval", input_payload={"instruction": instruction}
        ) as step:
            files = await self._select_files(
                runtime,
                space_ids=space_ids,
                instruction=instruction,
                explicit_files=explicit_files,
                top_k=top_k,
                workdir=workdir,
            )
            step.set_output(
                files=[
                    {"path": f["path"], "chars": len(f["content"] or ""), "score": f.get("score")}
                    for f in files
                ]
            )
            runtime.emit("files", {"files": [f["path"] for f in files]})

        if not files:
            raise ValueError(
                "未检索到可修改的代码文件：请在代码空间中导入文件，"
                "或通过 files 指定文件（需配合 workdir 或代码空间）。"
            )

        # 步骤 2：生成补丁（含沙箱反馈修正循环）
        sandbox = self._resolve_sandbox(runtime)
        patches: list[dict[str, Any]] = []
        sandbox_status = "skipped"
        sandbox_output = ""
        attempts = 0
        for round_index in range(max_fix_rounds + 1):
            attempts = round_index + 1
            async with runtime.step(
                f"生成补丁（第 {attempts} 轮）",
                "patch",
                input_payload={"files": [f["path"] for f in files]},
            ) as step:
                round_patches: list[dict[str, Any]] = []
                feedback = ""
                if sandbox_output and sandbox_status == "failed":
                    feedback = (
                        f"\n\n上一次修改后测试失败，输出如下，请据此修正：\n{sandbox_output[:1500]}"
                    )
                for file_info in files:
                    generated = await self.patcher.generate(
                        runtime,
                        file_path=file_info["path"],
                        current_content=file_info["content"] or "",
                        instruction=instruction + feedback,
                    )
                    round_patches.append(generated)
                step.set_output(
                    changed_files=[p["file_path"] for p in round_patches if p["changed"]],
                    attempt=attempts,
                )

            if workdir and any(p["changed"] for p in round_patches):
                # 在沙箱工作目录写入候选修改并运行测试
                for patch in round_patches:
                    if patch["changed"]:
                        write_file_safely(Path(workdir), patch["file_path"], patch["new_content"])
                result = await sandbox.run_tests(
                    workdir,
                    command=test_command,
                    trace_id=runtime.trace_id,
                    parent_span_id=runtime.context.span_id,
                )
                sandbox_status = result.status
                sandbox_output = result.output
                async with runtime.step(
                    f"沙箱测试（第 {attempts} 轮）",
                    "sandbox",
                    input_payload={"command": result.command},
                ) as step:
                    step.set_output(
                        status=result.status,
                        exit_code=result.exit_code,
                        output=result.output[:1000],
                    )
            else:
                sandbox_status = "skipped"
                sandbox_output = "未提供 workdir，跳过沙箱测试"
                break

            patches = round_patches
            if sandbox_status == "passed":
                break

        if not patches:
            patches = round_patches

        # 步骤 3：补丁落库（diff_patches）
        from app_server.core.store.repository import Repositories

        stored_patches = []
        async with runtime.database.session() as session:
            repos = Repositories(session)
            for patch in patches:
                if not patch["changed"]:
                    continue
                stored = await repos.tasks.add_patch(
                    task_id=runtime.task_id,
                    file_path=patch["file_path"],
                    unified_diff=patch["unified_diff"],
                    original_code_snippet=patch["original_content"],
                    modified_code_snippet=patch["new_content"],
                    sandbox_status=sandbox_status,
                    sandbox_output=sandbox_output[:4000],
                    retry_count=attempts - 1,
                    review_status="pending",
                )
                stored_patches.append(stored)

        if stored_patches:
            try:
                import sys
                from pathlib import Path as _Path
                _root = str(_Path(__file__).resolve().parents[4])
                if _root not in sys.path: sys.path.insert(0, _root)
                from platform_bridge.storage_client import enabled as storage_enabled, store_json
                if storage_enabled():
                    store_json(f"{getattr(runtime, 'tenant_id', 'default') or 'default'}/{runtime.task_id}/coding/patches.json", {
                        "task_id": runtime.task_id,
                        "patches": [p.model_dump(mode="json") for p in stored_patches],
                    }, tenant=getattr(runtime, 'tenant_id', 'default') or 'default')
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger(__name__).warning(
                    "event=degrade component=storage reason=upload_failed fallback=local trace_id=%s error=%s",
                    runtime.task_id, exc)

        # 步骤 4：人工审批（挂起）
        review_status = "none"
        pending_approval = require_approval and bool(stored_patches)
        if pending_approval:
            runtime.context.status = "waiting_approval"
            review_status = "pending"
            runtime.emit(
                "approval",
                {
                    "patches": [
                        {
                            "id": p.id,
                            "file_path": p.file_path,
                            "unified_diff": p.unified_diff,
                            "sandbox_status": p.sandbox_status,
                        }
                        for p in stored_patches
                    ],
                    "status": "waiting_approval",
                },
            )
            runtime.trace(
                "coding_patch_review_requested",
                kind="approval",
                attrs={
                    "patches": [p.id for p in stored_patches],
                    "sandbox_status": sandbox_status,
                },
            )

        summary_lines = [
            f"## 修改方案（{instruction}）",
            "",
            f"- 涉及文件：{', '.join(p.file_path for p in stored_patches) or '无'}",
            f"- 沙箱测试：{sandbox_status}",
            f"- 尝试轮次：{attempts}",
            f"- 审批状态：{'pending（待人工审批）' if pending_approval else review_status}",
            "",
        ]
        for patch in stored_patches:
            summary_lines.extend(
                [
                    f"### {patch.file_path}",
                    "```diff",
                    patch.unified_diff.rstrip("\n"),
                    "```",
                    "",
                ]
            )
        if sandbox_output:
            summary_lines.extend(
                ["### 沙箱输出", "```", sandbox_output[:2000], "```", ""]
            )
        output = "\n".join(summary_lines)

        citations = []
        for index, patch in enumerate(stored_patches, start=1):
            evidence = EvidenceItem(
                id=new_id("evidence"),
                source_type="code_file",
                uri=patch.file_path,
                title=Path(patch.file_path).name,
                line_start=1,
                line_end=max(1, len((patch.original_code_snippet or "").splitlines())),
                snippet=(patch.original_code_snippet or "")[:2000],
                confidence=1.0,
            )
            runtime.add_evidence(evidence, citation_index=index)
            citations.append(
                {
                    "evidence_id": evidence.id,
                    "citation_index": index,
                    "claim_text": f"修改 {patch.file_path}",
                    "is_verified": True,
                }
            )

        return ProfileResult(
            output_result=output,
            citations=citations,
            extras={
                "files": [f["path"] for f in files],
                "patches": [p.model_dump(mode="json") for p in stored_patches],
                "sandbox_status": sandbox_status,
                "attempts": attempts,
                "review_status": review_status,
            },
        )


__all__ = ["CodingProfile"]
