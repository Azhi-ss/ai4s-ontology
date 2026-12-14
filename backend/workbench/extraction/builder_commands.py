"""Minimal Builder harness context block, `/search` `/build` `/refine` command expander, and `candidates.json` sync."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Literal

from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
)

BuilderSlashCommand = Literal["search", "build", "refine"]
BUILDER_SLASH_COMMANDS: tuple[str, ...] = ("/search", "/build", "/refine")

_SLASH_RE = re.compile(r"^/(search|build|refine)(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)


def parse_builder_slash_command(text: str) -> tuple[BuilderSlashCommand | None, str]:
    """Parse leading `/search`, `/build`, or `/refine` command (never `/review`)."""
    cleaned = (text or "").strip()
    m = _SLASH_RE.match(cleaned)
    if not m:
        return None, cleaned
    cmd = m.group(1).lower()
    arg = (m.group(2) or "").strip()
    return cmd, arg  # type: ignore[return-value]


def expand_builder_command(cmd: BuilderSlashCommand, arg: str) -> str:
    """Expand `/search`, `/build`, or `/refine` into a concise 13–17 line operational instruction."""
    clean_arg = (arg or "").strip()

    if cmd == "search":
        target = clean_arg or "围绕当前建模目标检索高相关开放获取代表性文献"
        return "\n".join(
            [
                "[命令：/search — 检索与更新候选文献]",
                f"检索需求：{target}",
                "",
                "请严格按以下步骤执行（本轮严禁创建或修改 `draft.json`）：",
                "1. 若本会话尚未阅读，先用 `bash` 查看 `skills/workbench-ops/SKILL.md` 与 `skills/materials-kg-method/references/literature-search.md`。",
                "2. 提炼 1～2 条高召回英文学术检索式，运行 `python3 extraction_cli.py search --query \"<英文检索式>\"`（补搜加 `--append`）生成或更新 `candidates.json`。",
                "3. 核对 `candidates.json` 已落盘且包含规范字段（优先勾选 `is_oa_fulltext: true` 的开放全文论文，可微调 `selected` 与 `relevance_reason`）。",
                "4. 在回复中简述建议的 TBox 建模范围、排除边界与候选文献概览，随后立即结束本轮等待用户在界面勾选确认。",
            ]
        )

    if cmd == "build":
        note = clean_arg or "按当前已勾选确认的候选文献及已上传文献构建本体草稿"
        return "\n".join(
            [
                "[命令：/build — 基于已确认文献构建本体草稿]",
                f"构建说明：{note}",
                "",
                "用户已授权本轮落刀生成或重建 `draft.json`，请闭环执行：",
                "1. 若本会话尚未完整阅读，先用 `bash` 查看 `skills/workbench-ops/SKILL.md`、`skills/domain-ontology-design/SKILL.md` 与 `skills/domain-ontology-studio/references/workbench-contract.md`，并运行 `python3 extraction_cli.py ont summary`。",
                "2. 运行 `python3 extraction_cli.py fetch --selected` 将已勾选候选文献全文拉取至 `papers/`，精读 `papers/*.md` 相关章节与 `[¶n]` 段落。",
                "3. 恪守 TBox 类与实例边界（排除具体批号、单次实验数值与设备型号；冷启动须同时写入非空 `domain-rules.txt`），从 `papers/*.md` 逐字连续复制 `quote`（不含 `[¶n]` 前缀），写出 `draft.json`。",
                "4. 必须运行 `python3 extraction_cli.py validate` 自检（自动编译 `modeling-notes.json` 与 `studio_bundle/`），若有结构错误须逐项修复至 `exit 0`。",
                "5. 简要汇报本次构建的类树层级、四类词项规模与文献证据覆盖摘要，严禁自动发布。",
            ]
        )

    if cmd == "refine":
        instruction = clean_arg or "按用户刚才确认的修改方案原位调整当前草稿"
        return "\n".join(
            [
                "[命令：/refine — 已授权原位精修本体草稿]",
                f"修改指令：{instruction}",
                "",
                "用户已显式授权直接修改工作区 `draft.json`（无需再次反问确认）：",
                "1. 按需查阅 `skills/workbench-ops/SKILL.md`，读取当前 `draft.json` 与相关 `papers/*.md` 原文段落（若指令要求补查新文献可先调 `extraction_cli.py search` / `fetch`）。",
                "2. 在既有 `draft.json` 上精准执行局部增、删、改（严禁推倒重来丢失无关合格词项）：",
                "   - 调整父类、属性归属或关系端点时确保目标 `code` 存在且无继承环；删除词项时同步清理关联引用与 `evidence`；",
                "   - 新增或改写实证词项的 `quote` 必须从 `papers/*.md` 连续逐字复制，指标 `units` 须有原文依据。",
                "3. 修改后必须运行 `python3 extraction_cli.py validate`，修复所有结构错误直至 `exit 0`。",
                "4. 用 2～4 句简明中文汇报本轮具体增/删/改的词项（列出 `code` 与中文名）及校验结果。",
            ]
        )

    raise ValueError(f"Unsupported builder command: {cmd!r}")


def build_builder_workspace_context(
    *,
    mode: str,
    domain_id: str,
    domain_name: str,
    baseline_version: str,
) -> str:
    """Build the 34-line first-turn workspace guide injected once at the start of a FreeHand Builder session."""
    mode_desc = (
        f"从零冷启动建新领域（`cold_start`，目标 `{domain_name}` / `{domain_id}`，空基线 `0.0.0` -> `V0.1`）"
        if mode == "cold_start"
        else f"已有领域增量建模（`incremental`，目标 `{domain_name}` / `{domain_id}`，锁定基线 `{baseline_version}`）"
    )
    lines = [
        "<workspace_context>",
        f"当前任务：{mode_desc}",
        "沙箱边界：公网直连已阻断，仅通过 `python3 extraction_cli.py` 调用本地白名单学术检索/拉文与毫秒级校验桥；严禁自动发布。",
        "",
        "工作区目录约定（当前目录可读写，`skills/` 为只读挂载）：",
        "- `baseline/ontology.json`：当前领域基线本体（用 `python3 extraction_cli.py ont summary|search|show` 查询，禁止重写已有码）",
        "- `domain-rules.txt`：领域抽取补充规则（冷启动建稿时须补齐非空规则）",
        "- `candidates.json`：候选文献列表（由 `python3 extraction_cli.py search` 生成/更新，前端据此展示选文勾选卡）",
        "- `papers/` 与 `literature-manifest.json`：已上传或 `extraction_cli.py fetch` 拉取的 `[¶n]` 分段解析全文",
        "- `draft.json` 与 `modeling-notes.json`：本体增量提案草稿与建模说明（`validate` 通过后同步生成 `studio_bundle/`）",
        "",
        "沙箱 `skills/` 按需阅读索引（用哪步再通过 `bash` `cat` 阅读对应文件，禁止凭记忆瞎编 schema）：",
        "- `skills/workbench-ops/SKILL.md`：`extraction_cli.py` 子命令、`candidates.json` / `draft.json` 字段规范与 `validate` 要求",
        "- `skills/materials-kg-method/SKILL.md`（及 `references/literature-search.md`）：检索策略、范围界定与全文核验",
        "- `skills/domain-ontology-design/SKILL.md`：7 步文献驱动 TBox 建模、类与实例区分及连续逐字 `quote` 规范",
        "- `skills/domain-ontology-studio/references/workbench-contract.md`：`kg-ontology-1` 契约与 `scripts/build_bundle.py`",
        "",
        "人机交互与读写铁律（必须严格执行）：",
        "1. **定资料停顿**：新议题需要在线找文献时（除非用户首句明确要求全自动一键直接建完初稿，或已上传文献明确要求直接建本体），先读 `skills/workbench-ops/SKILL.md` 并运行 `python3 extraction_cli.py search` 写好 `candidates.json`，在回复中简述建议范围与候选文献后**直接结束本轮等待用户勾选确认**，不要擅自开抽 `draft.json`。",
        "2. **普通对话默认只读（防乱改稿铁律）**：未带 `/build` 或 `/refine` 命令时（尤其已有 `draft.json` 后），对用户的提问、质疑或模糊修改想法一律按**只读探讨模式**处理——可用 `bash` 查 `draft.json` 与 `papers/*.md` 原文，解释依据或**列出具体准备增/删/改哪几项并询问「按这个改吗？」**，**严禁修改 `draft.json`**；只有当用户明确回复确认（如「好 / 改吧 / 按刚说的改」）或显式使用 `/refine`、`/build` 时，才落刀修改 `draft.json`。",
        "3. **写稿必自检闭环**：凡被授权写入或修改 `draft.json`，必须在当轮运行 `python3 extraction_cli.py validate` 修复至结构零错误（`exit 0`）后再结束本轮；严禁自动发布。",
        "</workspace_context>",
    ]
    return "\n".join(lines)


def build_legacy_session_upgrade_note() -> str:
    """One-time 8-line note when continuing a pre-refactor historical session (`transcript.json` already populated)."""
    return "\n".join(
        [
            "[工作区升级提示]",
            "- 沙箱已挂载只读 `skills/workbench-ops/SKILL.md`、`baseline/ontology.json` 与 `papers/`，校验命令升级为毫秒级 `python3 extraction_cli.py validate`（勿再调慢速 `review-draft`）。",
            "- 普通对话未带 `/build` 或 `/refine` 时默认**只读探讨**：面对提问或模糊修改建议仅查稿/查原文并列出拟改方案询问「按这个改吗？」，严禁擅改 `draft.json`；仅在用户明确确认或发送 `/refine`、`/build` 时修改 `draft.json` 并跑通 `extraction_cli.py validate`。",
        ]
    )


def file_sha256_no_symlink(workspace_dir: Path, rel_path: str) -> str | None:
    """Return SHA-256 hex of `workspace_dir / rel_path`, or `None` if absent (raises on symlink)."""
    try:
        raw = safe_read_bytes_no_symlink(workspace_dir, rel_path)
    except FileNotFoundError:
        return None
    return hashlib.sha256(raw).hexdigest()


def _describe_oa_label(item: dict[str, Any]) -> str:
    if item.get("source_kind") == "uploaded" or item.get("source") == "uploaded":
        return str(item.get("oa_status_label") or "本地已上传全文")
    if item.get("has_jats_xml") and item.get("pmcid"):
        return f"PMC JATS XML 全文直取 ({item['pmcid']})"
    if item.get("is_oa_fulltext") or item.get("fetchable_via_whitelist"):
        if item.get("arxiv_id"):
            return f"arXiv OA PDF 可拉取 ({item['arxiv_id']})"
        if item.get("source_kind") == "domain" or item.get("source") == "domain":
            return f"领域库内已收录全文 ({item.get('source_id') or 'included'})"
        return "白名单 OA 全文可拉取"
    if item.get("is_oa"):
        return "开放获取（非白名单直链，建议上传 PDF/XML）"
    return "仅元数据（闭源或无直链，需上传本地全文）"


def normalize_candidate_item(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a candidate paper dict so BOTH `candidates.json` spec fields and UI card fields exist."""
    title = str(raw.get("title") or "Untitled Article").strip()
    doi = raw.get("doi")
    pmcid = raw.get("pmcid")
    arxiv_id = raw.get("arxiv_id")
    dedup_seed = str(doi or pmcid or arxiv_id or raw.get("source_id") or title).strip().lower()
    cid = str(raw.get("candidate_id") or f"cand_{hashlib.sha256(dedup_seed.encode('utf-8')).hexdigest()[:8]}")

    venue = str(raw.get("venue") or raw.get("journal") or "").strip()
    oa_url = raw.get("oa_url") or raw.get("oa_pdf_url")
    oa_pdf_url = raw.get("oa_pdf_url") or (
        oa_url if isinstance(oa_url, str) and not oa_url.endswith("/fullTextXML") else None
    )
    has_jats = bool(raw.get("has_jats_xml") or (isinstance(oa_url, str) and oa_url.endswith("/fullTextXML")))
    is_oa_ft = bool(
        raw.get("is_oa_fulltext")
        if "is_oa_fulltext" in raw
        else (raw.get("fetchable_via_whitelist") or has_jats or oa_pdf_url)
    )
    raw_sources_hit = raw.get("sources_hit")
    if isinstance(raw_sources_hit, list) and raw_sources_hit:
        sources_hit = [str(s) for s in raw_sources_hit if str(s).strip()]
    elif raw.get("source"):
        sources_hit = [s for s in str(raw["source"]).split("+") if s.strip()]
    else:
        sources_hit = ["search"]

    source_kind = str(raw.get("source_kind") or "").strip()
    if source_kind not in ("search", "uploaded", "domain"):
        if raw.get("source") == "uploaded" or cid.startswith("up_"):
            source_kind = "uploaded"
        elif raw.get("source") == "domain":
            source_kind = "domain"
        else:
            source_kind = "search"

    reason = str(
        raw.get("relevance_reason")
        or raw.get("recommendation_reason")
        or ("具备开放获取全文，可用于实证逐字引句提取。" if is_oa_ft else "相关文献元数据。")
    ).strip()

    item: dict[str, Any] = {
        "candidate_id": cid,
        "source_kind": source_kind,
        "source_id": raw.get("source_id"),
        "title": title,
        "authors": [str(a) for a in (raw.get("authors") or []) if str(a).strip()][:8],
        "year": raw.get("year"),
        "venue": venue,
        "journal": venue,
        "doi": doi,
        "pmcid": pmcid,
        "arxiv_id": arxiv_id,
        "oa_url": oa_url,
        "oa_pdf_url": oa_pdf_url,
        "is_oa_fulltext": is_oa_ft,
        "fetchable_via_whitelist": is_oa_ft,
        "source": "+".join(sources_hit),
        "sources_hit": sources_hit,
        "abstract": str(raw.get("abstract") or "")[:1200],
        "is_oa": bool(raw.get("is_oa") or is_oa_ft),
        "has_jats_xml": has_jats,
        "selected": bool(raw.get("selected")),
        "relevance_reason": reason,
        "recommendation_reason": reason,
    }
    item["oa_status_label"] = str(raw.get("oa_status_label") or _describe_oa_label(item))
    return item


def load_workspace_candidates(
    session_dir: Path,
    existing_candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Read & normalize `session_dir/candidates.json`, preserving uploaded session candidates."""
    try:
        raw_bytes = safe_read_bytes_no_symlink(session_dir, "candidates.json")
    except (FileNotFoundError, UnsafeWorkspacePathError):
        return [normalize_candidate_item(c) for c in existing_candidates if isinstance(c, dict)]

    try:
        parsed = json.loads(raw_bytes.decode("utf-8-sig"))
    except Exception:  # noqa: BLE001
        return [normalize_candidate_item(c) for c in existing_candidates if isinstance(c, dict)]

    raw_list = (
        parsed
        if isinstance(parsed, list)
        else (parsed.get("candidates") if isinstance(parsed, dict) and isinstance(parsed.get("candidates"), list) else [])
    )
    normalized = [normalize_candidate_item(x) for x in raw_list if isinstance(x, dict)]
    seen_ids = {c["candidate_id"] for c in normalized}
    seen_sids = {c.get("source_id") for c in normalized if c.get("source_id")}

    uploaded_preserved = [
        normalize_candidate_item(c)
        for c in existing_candidates
        if isinstance(c, dict)
        and c.get("source_kind") == "uploaded"
        and c.get("candidate_id") not in seen_ids
        and (not c.get("source_id") or c.get("source_id") not in seen_sids)
    ]
    return uploaded_preserved + normalized


def sync_candidates_to_workspace(session_dir: Path, candidates: list[dict[str, Any]]) -> None:
    """Write normalized `candidates.json` into `session_dir` (no-op if empty and file absent)."""
    normalized = [normalize_candidate_item(c) for c in candidates if isinstance(c, dict)]
    if not normalized and not (session_dir / "candidates.json").exists():
        return
    payload = (json.dumps(normalized, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    safe_write_bytes_no_symlink(session_dir, "candidates.json", payload)
