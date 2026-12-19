"""顶层 M1–M8 模块 API：定义、平台 (材料 × M_i) 矩阵、单材料模块索引、单模块问答守卫。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from workbench.config import WorkbenchSettings, get_settings
from workbench.modules import (
    MODULE_IDS,
    guard_cross_module,
    material_module_cells,
    module_definitions,
    normalize_module_id,
    platform_module_matrix,
)
from workbench.qa_engine.sessions import list_sessions

router = APIRouter()


@router.get("/top-modules")
def get_top_modules() -> dict[str, Any]:
    """The single authoritative M1–M8 top-level definition set shared by all four pages."""
    return {"modules": module_definitions()}


@router.get("/module-matrix")
def get_module_matrix(
    domains: str | None = Query(default=None, description="逗号分隔的 domain_id 过滤"),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """(材料 × M_i) 覆盖矩阵：每个格子标 `built` / `empty` 与术语计数。"""
    wanted = [d.strip() for d in (domains or "").split(",") if d.strip()] or None
    return platform_module_matrix(settings.data_dir, domain_ids=wanted)


@router.get("/domains/{domain_id}/module-index")
def get_domain_module_index(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """单个材料在各 M1–M8 模块下的术语索引（本体图谱页顶栏筛选使用）。"""
    try:
        return material_module_cells(settings.data_dir, domain_id, version=version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class ModuleGuardRequest(BaseModel):
    question: str = ""
    locked_module: str | None = None
    domain_id: str | None = None


@router.post("/qa/module-guard")
def post_module_guard(
    body: ModuleGuardRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """单模块边界守卫：判定问题是否跨出所锁模块，并给出双路分流目标。

    `built` 表示平台是否已有该 `(材料 × 目标模块)` 图谱；`existing_session_id`
    是该模块下已存在的问答会话（用于「切换到该模块问答会话 →」）。
    """
    domain_id = (body.domain_id or "").strip() or None
    built_modules: list[str] = []
    if domain_id:
        try:
            cells = material_module_cells(settings.data_dir, domain_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        built_modules = [c["module_id"] for c in cells["modules"] if c["built"]]

    result = guard_cross_module(body.question, body.locked_module, built_modules=built_modules)
    if result.get("in_scope") is False and domain_id:
        target = result.get("target_module")
        sessions = list_sessions(settings.data_dir, domain_id)
        match = next(
            (
                s
                for s in sessions
                if normalize_module_id(s.get("module_id")) == target
            ),
            None,
        )
        result["existing_session_id"] = match.get("session_id") if match else None
    return result


@router.get("/modules/ids")
def get_module_ids() -> dict[str, Any]:
    """模块 id 短列表（前端下拉与筛选复用）。"""
    return {"module_ids": list(MODULE_IDS)}
