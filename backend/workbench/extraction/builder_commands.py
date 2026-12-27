"""Minimal Builder harness context block, `/search` `/build` `/refine` command expander, and `candidates.json` sync."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Literal

from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
)
from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULE_BY_ID,
    ATLAS_MODULE_IDS,
    module_label,
    normalize_module_ids,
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
    """Expand `/search`, `/build`, or `/refine` into a concise 13–16 line operational instruction."""
    clean_arg = (arg or "").strip()

    if cmd == "search":
        target = clean_arg or "围绕当前建模目标检索高相关开放获取代表性文献"
        return "\n".join(
            [
                "[命令：/search — 检索与更新候选文献]",
                f"检索需求：{target}",
                "",
                "请严格按以下步骤执行（本轮严禁创建或修改 `draft.json`）：",
                "1. 若本会话尚未阅读，先用 `bash` 查看：",
                "   - `skills/workbench-ops/SKILL.md`",
                "   - `skills/materials-kg-method/references/literature-search.md`",
                "2. 提炼 1～2 条高召回英文学术检索式，运行 `python3 extraction_cli.py search --query \"<英文检索式>\"`（补搜加 `--append`）。",
                "3. 核对 `candidates.json` 已落盘且包含规范字段：",
                "   - 优先勾选 `is_oa_fulltext: true` 的开放全文论文；",
                "   - 按相关性补充或微调 `selected` 与 `relevance_reason`。",
                "4. 在回复中简述建议的 TBox 建模范围、排除边界与候选文献概览。",
                "5. 汇报后立即结束本轮等待用户在界面勾选确认，严禁提前构建 `draft.json`。",
            ]
        )

    if cmd == "build":
        note = clean_arg or "按当前已勾选确认的候选文献及已上传文献构建本体草稿"
        return "\n".join(
            [
                "[命令：/build — 基于已确认文献高效构建本体草稿]",
                f"构建说明：{note}",
                "",
                "用户已授权本轮落刀生成或重建 `draft.json`，请走极简 4 步高速闭环（目标 4～6 轮完成，勿反复展开长篇参考或 `grep` 源码）：",
                "1. **一次合并只读摸底**：",
                "   - 单次 `bash` 同时查看 `TARGET.md`、`python3 extraction_cli.py ont summary` 与 `python3 extraction_cli.py papers`；",
                "   - 若 `papers/*.md` 已有文件，**跳过 `fetch --selected`**；所需 schema 与规则已集中于 `skills/workbench-ops/SKILL.md`。",
                "2. **精准读文取证（1～2 轮）**：",
                "   - 精读 `papers/*.md` 相关核心段落，摘取最短、精确连续逐字 `quote`（不含 `[¶n]` 前缀）；",
                "   - 恪守 TBox 类与实例边界（排除具体牌号、试样编号、单次实验值与商用仪器型号）。",
                "3. **单次批量原子写稿**：",
                "   - 聚焦用户要求与 `TARGET.md` 边界保持精炼规模（常规 4～10 个核心词项，定义 1～2 句）；",
                "   - 用**一次** `python3 extraction_cli.py draft upsert --stdin <<'JSON' ... JSON` 提交全量 `draft.json`（冷启动附非空 `extraction_rules_addition`），禁手搓大型脚本。",
                "4. **一次门禁自检收口**：",
                "   - 运行 `python3 extraction_cli.py validate`，若有报错立即用 `draft patch|remove` 精准修复至退出码 `0` 后简明汇报，严禁自动发布。",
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
                "1. 当前工作目录即会话工作区根（禁止 `cd ..` 或写 `/tmp/`）；用 `python3 extraction_cli.py draft show` 查看当前草稿，按需阅读 `papers/*.md` 原文段落。",
                "2. 若修改指令要求补查新文献，可先调用 `extraction_cli.py search --append` 与 `extraction_cli.py fetch`。",
                "3. 优先使用原子命令 `python3 extraction_cli.py draft patch|upsert|remove` 在既有 `draft.json` 上精准增删改（严禁推倒重来丢失无关合格词项）：",
                "   - 调整父类、属性归属或关系端点时确保目标 `code` 存在且无继承环；",
                "   - 删除词项时同步清理关联引用与 `evidence`；",
                "   - 新增或改写实证词项的 `quote` 须从 `papers/*.md` 连续逐字复制，指标 `units` 须有原文依据。",
                "4. 修改后必须运行 `python3 extraction_cli.py validate`，修复所有结构错误直至 `exit 0`。",
                "5. 用 2～4 句简明中文汇报本轮具体增/删/改的词项（列出 `code` 与中文名）及校验结果。",
            ]
        )

    raise ValueError(f"Unsupported builder command: {cmd!r}")


def build_builder_workspace_context(
    *,
    mode: str,
    domain_id: str,
    domain_name: str,
    baseline_version: str,
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
) -> str:
    """Build the first-turn workspace guide injected once at the start of a FreeHand Builder session."""
    mode_desc = (
        f"从零冷启动新建材料统一大图（`cold_start`，目标 `{domain_name}` / `{domain_id}`，空基线 `0.0.0` -> `V0.1`）"
        if mode == "cold_start"
        else f"已有材料统一大图增量融合（`incremental`，目标 `{domain_name}` / `{domain_id}`，完整基线 `{baseline_version}`）"
    )
    mids = normalize_module_ids(target_module_ids, target_module_id)
    target_lines: list[str] = []
    if mids:
        selected_desc = "、".join(f"{m} {module_label(m)}" for m in mids)
        target_lines.append(
            f"- **目标建模分区（{len(mids)}/8）**：`{selected_desc}`（已挂载 `TARGET.md`；新增词项 `module` 请按实际语义填为已勾选分区，如 `{mids[0]} {module_label(mids[0])}`）"
        )
        if len(mids) == 1:
            mod = ATLAS_MODULE_BY_ID[mids[0]]
            anchors = " / ".join(mod["standard_anchors"])
            target_lines.extend(
                [
                    f"  - 顶层标准锚点：{anchors}",
                    f"  - 留白自建：{mod['blank_summary']}",
                    f"  - 负边界红线（`G12_MODULE_BOUNDARY` 拦截）：{mod['negative_boundary']}",
                ]
            )
        elif len(mids) < len(ATLAS_MODULE_IDS):
            unselected = "、".join(
                f"{m} {module_label(m)}" for m in ATLAS_MODULE_IDS if m not in set(mids)
            )
            target_lines.extend(
                [
                    "  - **多分区融合建图**：允许在已勾选的多个分区内同步建模，并建立跨分区语义关联边（如 `M1 成分 → M2 工艺 → M3 结构 → M4 性能 → M5 服役` 及 `M6–M8` 观测连线）。",
                    f"  - 未勾选分区红线（`G12_MODULE_BOUNDARY` 拦截）：禁止越界写入未勾选分区（{unselected}）。",
                ]
            )
        else:
            target_lines.append(
                "  - **全 8 模块 World Model**：C-PSPP 与认知观测域全开放，请为该材料构建一张连通的八分区统一大图，各词项标注对应 `M1`..`M8` `module` 字段。"
            )
    if mode == "incremental":
        target_lines.append(
            "- **T-Box 稳定 / A-Box 持续叠加（`G13_TBOX_STABILITY`）**：当前 `baseline/ontology.json` 含该材料全部已建分区；增量融合时严禁删除或改写既有顶层核心骨架类与未勾选分区的已有节点，新分区子类与 A-Box 实例/参数直接融合挂载到同一张大图中。"
        )
    lines = [
        "<workspace_context>",
        f"当前任务：{mode_desc}",
        *target_lines,
        "运行环境：当前工作目录 `.` 即为受控 Seatbelt 沙箱会话工作区（禁止 `cd ..` 或写入 `/tmp/`），公网直连已阻断。",
        "平台命令：统一通过 `python3 extraction_cli.py`（含 `draft show|upsert|patch|remove`、`ont`、`papers`、`validate`）操作草稿与校验；严禁自动发布。",
        "",
        "工作区目录约定（当前目录可读写，`skills/` 为只读挂载）：",
        "- `baseline/ontology.json`：当前领域基线本体（用 `python3 extraction_cli.py ont summary|search|show` 查询，禁止重写已有码）",
        "- `domain-rules.txt`：领域抽取补充规则（冷启动建稿时须补齐非空规则）",
        "- `candidates.json`：候选文献列表（由 `python3 extraction_cli.py search` 生成/更新，前端据此渲染选文勾选卡）",
        "- `papers/` 与 `literature-manifest.json`：已上传或 `extraction_cli.py fetch` 拉取的 `[¶n]` 分段解析全文",
        "- `draft.json` 与 `modeling-notes.json`：本体增量提案草稿与建模说明（`validate` 通过后同步生成 `studio_bundle/`）",
        "",
        "沙箱 `skills/` 索引（默认仅按需读 `workbench-ops`，**勿反复展开大篇幅参考 Skill 或 `grep` CLI/脚本源码**）：",
        "- `skills/workbench-ops/SKILL.md`：全部 `draft.json` 字段、批量原子 `draft` CLI 与门禁规则（首选）",
        "- `skills/materials-kg-method/SKILL.md`：仅需联网搜文策略时参考",
        "- `skills/domain-ontology-design/SKILL.md`：仅需核对复杂 TBox 疑难建模边界时参考",
        "- `skills/domain-ontology-studio/references/workbench-contract.md`：仅需核对 `kg-ontology-1` 契约时参考",
        f"- 基线查询优先用只读 `ontology_graph`，范围锁定 `{domain_id}@{baseline_version}`，禁止改查其他领域/版本；冷启动无已发布基线时按空基线处理；**查私有 `draft.json` 一律用 `python3 extraction_cli.py draft show`，勿用 `ontology_graph` 查草稿词项**。",
        "",
        "人机交互与读写铁律（必须严格执行）：",
        "1. **定资料停顿**：",
        "   - 新议题需在线找文献时（除非用户首句明确要求全自动一键建完，或已上传文献明确要求直接建本体），先读 `skills/workbench-ops/SKILL.md` 并运行 `python3 extraction_cli.py search` 写出 `candidates.json`；",
        "   - 在回复中简述建议范围与候选文献后**直接结束本轮等待用户勾选确认**，不要擅自直接开抽 `draft.json`。",
        "2. **普通对话默认只读（防乱改稿铁律）**：",
        "   - 当未带 `/build` 或 `/refine` 命令时（尤其已有 `draft.json` 后），用户的提问、质疑或模糊修改想法一律按**只读探讨模式**处理；",
        "   - 可用 `bash` 查 `draft.json` 与 `papers/*.md` 原文，解释依据或**列出具体准备增/删/改哪几项并询问「按这个改吗？」**，**严禁修改 `draft.json`**；",
        "   - 只有当用户明确回复确认（如「好 / 改吧 / 按刚说的改」）或显式使用 `/refine`、`/build` 时，才落刀修改 `draft.json`。",
        "3. **写稿必自检闭环**：",
        "   - 凡被授权写入或修改 `draft.json`，必须在当轮沙箱内运行 `python3 extraction_cli.py validate`；",
        "   - 必须修复至结构零错误（`exit 0`）后再结束本轮，严禁自动发布。",
        "</workspace_context>",
    ]
    return "\n".join(lines)


def build_legacy_session_upgrade_note() -> str:
    """One-time note when continuing a pre-refactor historical session (`transcript.json` already populated)."""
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


def compute_draft_state_sha256(workspace_dir: Path) -> str | None:
    """Return composite SHA-256 of `draft.json` (+ `domain-rules.txt`), or `None` when `draft.json` is absent."""
    draft_sha = file_sha256_no_symlink(workspace_dir, "draft.json")
    if draft_sha is None:
        return None
    rules_sha = file_sha256_no_symlink(workspace_dir, "domain-rules.txt") or ""
    return hashlib.sha256(f"{draft_sha}:{rules_sha}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class BuilderCandidatePaper:
    """Typed candidate paper representation bridging `candidates.json` and frontend selection cards."""

    candidate_id: str
    source_kind: str
    source_id: str | None
    title: str
    authors: list[str]
    year: int | str | None
    venue: str
    doi: str | None
    pmcid: str | None
    arxiv_id: str | None
    oa_url: str | None
    oa_pdf_url: str | None
    is_oa_fulltext: bool
    sources_hit: list[str]
    abstract: str
    is_oa: bool
    has_jats_xml: bool
    selected: bool
    relevance_reason: str
    oa_status_label: str

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> BuilderCandidatePaper:
        title = str(raw.get("title") or "Untitled Article").strip()
        doi = raw.get("doi")
        pmcid = raw.get("pmcid")
        arxiv_id = raw.get("arxiv_id")
        dedup_seed = str(doi or pmcid or arxiv_id or raw.get("source_id") or title).strip().lower()
        cid = str(
            raw.get("candidate_id")
            or f"cand_{hashlib.sha256(dedup_seed.encode('utf-8')).hexdigest()[:8]}"
        )
        venue = str(raw.get("venue") or raw.get("journal") or "").strip()
        oa_url = raw.get("oa_url") or raw.get("oa_pdf_url")
        oa_pdf_url = raw.get("oa_pdf_url") or (
            oa_url if isinstance(oa_url, str) and not oa_url.endswith("/fullTextXML") else None
        )
        has_jats = bool(
            raw.get("has_jats_xml") or (isinstance(oa_url, str) and oa_url.endswith("/fullTextXML"))
        )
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
        is_oa = bool(raw.get("is_oa") or is_oa_ft)

        if raw.get("oa_status_label"):
            oa_label = str(raw["oa_status_label"])
        elif source_kind == "uploaded":
            oa_label = "本地已上传全文"
        elif has_jats and pmcid:
            oa_label = f"PMC JATS XML 全文直取 ({pmcid})"
        elif is_oa_ft and arxiv_id:
            oa_label = f"arXiv OA PDF 可拉取 ({arxiv_id})"
        elif is_oa_ft and source_kind == "domain":
            oa_label = f"领域库内已收录全文 ({raw.get('source_id') or 'included'})"
        elif is_oa_ft:
            oa_label = "白名单 OA 全文可拉取"
        elif is_oa:
            oa_label = "开放获取（非白名单直链，建议上传 PDF/XML）"
        else:
            oa_label = "仅元数据（闭源或无直链，需上传本地全文）"

        return cls(
            candidate_id=cid,
            source_kind=source_kind,
            source_id=raw.get("source_id"),
            title=title,
            authors=[str(a) for a in (raw.get("authors") or []) if str(a).strip()][:8],
            year=raw.get("year"),
            venue=venue,
            doi=doi,
            pmcid=pmcid,
            arxiv_id=arxiv_id,
            oa_url=oa_url,
            oa_pdf_url=oa_pdf_url,
            is_oa_fulltext=is_oa_ft,
            sources_hit=sources_hit,
            abstract=str(raw.get("abstract") or "")[:1200],
            is_oa=is_oa,
            has_jats_xml=has_jats,
            selected=bool(raw.get("selected")),
            relevance_reason=reason,
            oa_status_label=oa_label,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_id": self.source_id,
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "venue": self.venue,
            "journal": self.venue,
            "doi": self.doi,
            "pmcid": self.pmcid,
            "arxiv_id": self.arxiv_id,
            "oa_url": self.oa_url,
            "oa_pdf_url": self.oa_pdf_url,
            "is_oa_fulltext": self.is_oa_fulltext,
            "fetchable_via_whitelist": self.is_oa_fulltext,
            "source": "+".join(self.sources_hit),
            "sources_hit": list(self.sources_hit),
            "abstract": self.abstract,
            "is_oa": self.is_oa,
            "has_jats_xml": self.has_jats_xml,
            "selected": self.selected,
            "relevance_reason": self.relevance_reason,
            "recommendation_reason": self.relevance_reason,
            "oa_status_label": self.oa_status_label,
        }


def normalize_candidate_item(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a candidate paper dict via `BuilderCandidatePaper`."""
    return BuilderCandidatePaper.from_raw(raw).to_dict()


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
        else (
            parsed.get("candidates")
            if isinstance(parsed, dict) and isinstance(parsed.get("candidates"), list)
            else []
        )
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
    cand_path = resolve_contained_no_symlink(session_dir, "candidates.json", must_exist=False)
    if not normalized and not cand_path.exists():
        return
    payload = (json.dumps(normalized, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    safe_write_bytes_no_symlink(session_dir, "candidates.json", payload)
