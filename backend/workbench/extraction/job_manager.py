"""Single-instance mutex lock and asynchronous FreeHand online ontology extraction job manager (EXTRACTION-SPEC §6, §8)."""

from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Literal
import uuid

import httpx

from workbench.actor import ActorContext
from workbench.extraction.academic_search import fetch_academic_fulltext
from workbench.extraction.literature_service import (
    archive_cited_workspace_papers,
    validate_domain_slug,
)
from workbench.extraction.review_bridge import (
    ExtractionLoopbackBridge,
    evaluate_and_review_draft,
)
from workbench.extraction.sandbox import make_extraction_freehand_bash_wrapper
from workbench.extraction.skills_registry import (
    FREEHAND_PROMPT_MD_PATH,
    assert_freehand_prompt_untouched,
    get_vendored_skill_doc_paths,
)
from workbench.governance.store import (
    domain_dir,
    list_release_versions,
    read_domain_meta,
    read_literature_manifest,
    read_release_bundle,
    utc_now_iso,
)
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
)
from workbench.meta_schema.verbatim_matcher import parse_structured_markdown
from workbench.plugin_host.bundle_importer import (
    build_empty_baseline_bundle,
    ensure_cold_start_domain_baseline,
    import_draft_from_path,
)
from workbench.plugin_host.contract import DraftImportOptions
from workbench.qa_engine.freehand_adapter import _resolve_pricing_per_token
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import calltrace as fh_trace
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.llm_config import (
    RuntimeLlmConfig,
    _discover_pi_providers,
    _make_online_config,
    resolve_runtime_llm,
)

ExtractionMode = Literal["incremental", "cold_start"]
SANDBOX_CLI_SRC = Path(__file__).resolve().parent / "sandbox_cli.py"

STAGE_LABELS: dict[str, str] = {
    "queued": "排队等待启动",
    "initializing": "初始化工作区与挂载基线",
    "searching_papers": "在线四源学术检索中",
    "fetching_papers": "白名单拉取全文与文件头核验中",
    "running_freehand": "FreeHand 沙箱建本体抽取中",
    "structural_gate_and_review": "结构门禁（G01–G10）与 G11 独立复核中",
    "packaging_and_importing": "Studio 打包、原文归档与待审草稿入库中",
    "completed": "已完成（待负责人审阅发版）",
    "failed": "抽取任务失败",
    "cancelled": "已取消并释放互斥锁",
}


class ExtractionLockConflictError(RuntimeError):
    """Raised when attempting to start a new extraction job while another job holds the global mutex lock (HTTP 409)."""

    def __init__(self, running_job: dict[str, Any]) -> None:
        self.running_job = running_job
        jid = running_job.get("job_id", "unknown")
        dom = running_job.get("domain_name") or running_job.get("domain_id") or ""
        topic = running_job.get("topic") or ""
        super().__init__(
            f"全局单实例抽取互斥锁已被占用：任务 {jid}（领域：{dom}，议题：{topic[:60]}）正在运行中。"
        )


def _truthy_env(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def build_extraction_request_extra(model_name: str) -> dict[str, Any]:
    """Enable `thinking: {'type': 'disabled'}` for gateway-prefixed DeepSeek / GLM models (`dp-deepseek-*`, `DeepSeek-V4.1-Flash*`)."""
    low = (model_name or "").strip().lower()
    if "deepseek" in low or "glm" in low:
        return {"thinking": {"type": "disabled"}}
    return {}


def resolve_extraction_llm(data_dir: Path) -> tuple[RuntimeLlmConfig, dict[str, Any]]:
    """Resolve runtime LLM for online extraction and probe fallback DeepSeek Flash channel if primary auto-channel fails."""
    primary = resolve_runtime_llm(data_dir)
    extra = build_extraction_request_extra(primary.model)
    if not primary.online or not primary.api_key or not primary.base_url:
        return primary, extra

    # If configured via explicit env or custom config, trust directly; if `auto`, verify gateway reachability
    if primary.mode != "auto":
        return primary, extra

    def _probe(url: str, key: str, model_id: str, req_extra: dict[str, Any]) -> bool:
        try:
            with httpx.Client(timeout=10.0) as client:
                r = client.post(
                    url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": model_id,
                        "messages": [{"role": "user", "content": "Reply OK."}],
                        "max_tokens": 8,
                        **req_extra,
                    },
                )
                return r.status_code == 200
        except Exception:  # noqa: BLE001
            return False

    if _probe(primary.base_url, primary.api_key, primary.model, extra):
        return primary, extra

    # Fallback probe across local `~/.pi/agent/models.json` DeepSeek Flash channels
    _dp, _dm, pi_provs, candidates = _discover_pi_providers()
    cand_tuple = tuple(candidates)
    for pid, mid in (
        ("bohrium-dp", "dp-deepseek-v4.1-flash"),
        ("gpugeek", "DeepSeek-V4.1-Flash-1017"),
        ("bohrium-dp", "dp-deepseek-v4-pro"),
    ):
        prov = pi_provs.get(pid)
        if not prov:
            continue
        cand_extra = build_extraction_request_extra(mid)
        if _probe(str(prov["base_url"]), str(prov["api_key"]), mid, cand_extra):
            cfg = _make_online_config(
                mode="auto_fallback",
                source=f"pi_models:{pid}",
                provider_id=pid,
                base_url=str(prov["base_url"]),
                model=mid,
                api_key=str(prov["api_key"]),
                cand_tuple=cand_tuple,
                meta=(prov.get("model_meta") or {}).get(mid),
            )
            return cfg, cand_extra

    return primary, extra


def build_incremental_first_message(
    *,
    domain_name: str,
    baseline_version: str,
    topic: str,
    scope_boundary: str,
    has_mounted_papers: bool,
    allow_auto_search: bool,
) -> str:
    """Build first user prompt for `incremental` mode injected into untouched `freehand_runtime`."""
    skills = get_vendored_skill_doc_paths()
    full_topic = (
        f"{topic.strip()}\n补充范围与排除边界：{scope_boundary.strip()}"
        if scope_boundary.strip()
        else topic.strip()
    )

    if not has_mounted_papers:
        lit_workflow = (
            "1. **在线四源学术检索与拉取全文（当前 `sources/` 为空）**：\n"
            "   - 运行 `python extraction_cli.py lit search --query \"<英文核心检索式>\" --limit 8`（并行检索 OpenAlex / Europe PMC / Crossref / arXiv）。\n"
            "   - 挑选 **1～2 篇** 与议题高度相关且 `fetchable_via_whitelist: true`（优先带 `pmcid` JATS XML 或白名单 `oa_pdf_url`）的开放获取论文。\n"
            "   - 运行 `python extraction_cli.py lit fetch --pmcid <PMC...> --doi <10.xxxx/...>`（或 `--pdf-url <...>`）拉取全文、核验文件头并生成 `sources/<source_id>.md`。\n"
        )
    elif allow_auto_search:
        lit_workflow = (
            "1. **核查已挂载文献并按需补搜开放全文**：\n"
            "   - 先运行 `python extraction_cli.py lit list` 查看 `sources/*.md` 已挂载的文献并完整阅读相关章节段落（注意 `[¶n]` 段落内容）。\n"
            "   - 如已挂载文献足以支撑议题，直接进入建模；若存在关键概念缺口，可额外调用 `lit search` / `lit fetch` 补充 1 篇开放获取全文。\n"
        )
    else:
        lit_workflow = (
            "1. **精读工作区已挂载文献全文（本次任务已锁定文献范围，不执行外部搜网）**：\n"
            "   - 运行 `python extraction_cli.py lit list` 查看 `literature-manifest.json` 中已勾选文献及 `sources/*.md` 路径，并精读全文相关章节段落。\n"
        )

    search_cmds = (
        "- 在线四源检索文献：`python extraction_cli.py lit search --query \"...\" --limit 8`\n"
        "- 拉取开放全文并校验解析：`python extraction_cli.py lit fetch [--pmcid PMC...] [--doi 10.xxxx/...] [--arxiv ...] [--pdf-url ...]`\n"
        if allow_auto_search
        else ""
    )

    return f"""<context>
<task_role>
你在受控 Seatbelt 沙箱中执行「行业本体增量建模（建本体 TBox，非抽实例 ABox）」生产任务。
目标领域：{domain_name}（基线版本：`{baseline_version}`）
沙箱安全策略：公网直连已被内核禁止（`deny network*`），仅允许通过当前目录下的 `python extraction_cli.py` 访问宿主本地白名单学术检索与独立复核桥。任何步骤严禁自动发布正式版，产物统一进入待审草稿包。
</task_role>

<topic_and_boundary>
本次议题与严格边界：
{full_topic}
</topic_and_boundary>

<mounted_files_and_skills>
当前工作目录（可读写）：
- `baseline_ontology.json`：当前领域基线本体（`kg-ontology-1`）
- `domain-rules.txt`：当前领域抽取与建模补充规则
- `literature-manifest.json` 与 `sources/*.md`：正式计入文献清单与带章节/`[¶n]`段落号的解析全文
- `extraction_cli.py`：沙箱内专用 CLI 工具

只读原版三套建模 Skill 文档（动笔前必须先阅读核心规则）：
- `{skills["domain_ontology_design"]}`
- `{skills["steel_method_origin"]}`
- `{skills["workbench_contract"]}`
- `{skills["materials_kg_method"]}`
- `{skills["domain_ontology_studio"]}`
</mounted_files_and_skills>

<cli_commands>
- 查基线本体概览与核心父类：`python extraction_cli.py ont summary`
- 查基线已有概念防重（支持空格或 `|` 分隔多关键词）：`python extraction_cli.py ont search --query "关键词1|关键词2" [--kind all|entity|relation|property|parameter]`
- 看基线特定编码完整定义：`python extraction_cli.py ont show --code CODE1 CODE2`
- 看工作区已就绪文献：`python extraction_cli.py lit list`
{search_cmds}- 提交草稿执行确定性门禁（G01–G10 + G09 逐字引文校验 + `build_bundle.py` 6 件套打包）与 G11 独立大模型复核器（`ontology-auto-review-v1`）：
  `python extraction_cli.py review-draft --draft draft.json`（完整结果同步写入 `last_review_result.json`）
</cli_commands>

<draft_schema>
`draft.json` 采用 `domain-ontology-design` 标准增量提案格式（仅写本次新增词项，严禁重写基线已有词项；`parent` / `source` / `target` / `owners` 可直接引用基线已有实体 `code` 或本次新增实体 `code`；不要自行填写 `iri` 或 `upstream_refs`）：
```json
{{
  "analysis": {{
    "scope": "本次建模覆盖范围与明确排除边界",
    "competency_questions": ["本体增量拟支撑回答的 2-4 个领域能力问题"],
    "modeling_decisions": ["复用哪些基线已有码、为何将某概念建为实体/关系/属性/指标、排除了哪些具体试剂/样品批次/越界对象的取舍理由"]
  }},
  "additions": {{
    "entity_types": [
      {{"code": "PascalCaseClass", "name": "精炼中文行业术语", "definition": "显式可复用工作定义", "parent": "父类code", "module": "模块名"}}
    ],
    "relation_types": [
      {{"code": "camelCasePredicate", "name": "中文关系名", "definition": "关系方向与语义边界", "source": ["起点实体code"], "target": ["终点实体code"], "module": "领域关系"}}
    ],
    "properties": [
      {{"code": "camelCaseProp", "name": "中文属性名", "definition": "字面值或受控枚举含义", "owners": ["归属实体code"], "datatype": "xsd:string 或 enum:A|B", "module": "属性"}}
    ],
    "parameter_catalog": [
      {{"code": "camelCaseMetric", "name": "中文指标名", "definition": "指标操作定义与边界", "units": ["原文有据的物理单位，无量纲填1，禁填enum:..."], "module": "指标"}}
    ]
  }},
  "evidence": [
    {{
      "code": "对应新增词项code",
      "source_id": "literature-manifest中的source_id",
      "quote": "从sources/*.md原文中逐字连续复制的最短独立支撑原句（严禁改写、拼接、省略号或混入中文解释，不含[¶n]前缀标记；指标的quote必须含物理单位依据）",
      "modeling_reason": "该概念在原文中的角色及建为类/关系/属性/指标服务能力问题的理由"
    }}
  ],
  "conflicts": []
}}
```
</draft_schema>

<completion_criteria>
请高效闭环执行（可在单次 `bash` 调用中合并多条只读命令以节省轮次）：
0. 在一次 `bash` 中同时阅读 `{skills["domain_ontology_design"]}`、`{skills["steel_method_origin"]}`、`domain-rules.txt` 与 `python extraction_cli.py ont summary`。
{lit_workflow}2. **全面检索 `baseline_ontology.json` 防重与找准挂载点**：
   - 用 `ont search` 搜索中英文同义词；基线已有概念一律直接复用（记入 `modeling_decisions`），具体试剂配方实例、具体牌号批次、单次实验数值、具体设备型号一律禁止建类！
   - 建议用 Python 脚本直接从 `sources/*.md` 提取并核验 `quote in raw_md_text`，确保 G09 一次 100% 连续逐字命中。
3. **编写 `draft.json` 并运行 `python extraction_cli.py review-draft --draft draft.json`**：
   - 若确定性门禁或 `auto_review` 返回未通过，阅读 `last_review_result.json` 中的 `errors` / `issues` 修正后重跑 `review-draft` 直至返回 `"overall_approved": true`。
4. **交付确认**：确认 `studio_bundle/` 下 6 件套已生成，输出简洁总结结束任务。
</completion_criteria>
</context>
"""


def build_cold_start_first_message(
    *,
    domain_name: str,
    baseline_version: str,
    topic: str,
    scope_boundary: str,
    has_mounted_papers: bool,
    allow_auto_search: bool,
) -> str:
    """Build first user prompt for `cold_start` (0 baseline terms -> V0.1) injected into untouched `freehand_runtime`."""
    skills = get_vendored_skill_doc_paths()
    full_topic = (
        f"{topic.strip()}\n补充范围与排除边界：{scope_boundary.strip()}"
        if scope_boundary.strip()
        else topic.strip()
    )
    paper_note = (
        "工作区 `sources/` 已挂载用户预选/上传文献，请先用 `lit list` 查阅；若允许自主搜网（`allow_auto_search`），可继续分维度调用 `lit search` 与 `lit fetch` 补充至 3～5 篇代表性开放获取全文。"
        if has_mounted_papers
        else "工作区 `sources/` 当前为空，请按 `materials-kg-method` 多维检索矩阵分 2～4 组英文检索式调用 `lit search` 并调用 `lit fetch` 拉取 **3～5 篇** 高相关开放获取全文（优先带 `pmcid` JATS XML 或白名单 `oa_pdf_url`）。"
    )

    return f"""<context>
<task_role>
你在受控 Seatbelt 沙箱中执行「从零冷启动（空基线 `{baseline_version}`）构建整套行业通用本体 V0.1」生产任务。
目标新领域：{domain_name}（当前基线 4 组词项均为空数组 `[]`）
沙箱安全策略：公网直连已被内核禁止（`deny network*`），仅允许通过 `python extraction_cli.py` 访问宿主本地白名单四源学术检索桥与门禁/独立复核桥。产物统一进入待审草稿包。
</task_role>

<topic_and_boundary>
本次冷启动建模主题与严格边界：
{full_topic}
</topic_and_boundary>

<mounted_files_and_skills>
当前工作目录（可读写）：
- `baseline_ontology.json`：空基线骨架（`0` 个概念）
- `domain-rules.txt`：待你编写的本领域补充抽取规则（冷启动必填）
- `sources/` 与 `literature-manifest.json`：工作区正式计入文献与 `[¶n]` 解析全文
- `extraction_cli.py`：沙箱内专用 CLI 工具

只读原版三套建模 Skill 文档（动笔前必须先阅读核心方法与契约）：
- `{skills["materials_kg_method"]}`
- `{skills["materials_lit_search"]}`
- `{skills["materials_ont_design"]}`
- `{skills["domain_ontology_design"]}`
- `{skills["steel_method_origin"]}`
- `{skills["domain_ontology_studio"]}`
- `{skills["workbench_contract"]}`
- `{skills["studio_modeling_method"]}`
- `{skills["studio_atlas_design"]}`
</mounted_files_and_skills>

<cli_commands>
- 查基线状态：`python extraction_cli.py ont summary`
- 看已就绪文献：`python extraction_cli.py lit list`
- 在线四源检索文献：`python extraction_cli.py lit search --query "<英文检索式>" --limit 10`
- 白名单拉取开放获取全文：`python extraction_cli.py lit fetch [--pmcid PMC...] [--doi 10.xxxx/...] [--arxiv ...] [--pdf-url ...]`
- 提交草稿执行确定性门禁（G01–G10 + G09 逐字引文定位 + `build_bundle.py` 6 件套打包）与 G11 独立复核（`ontology-auto-review-v1`）：
  `python extraction_cli.py review-draft --draft draft.json`（完整结果同步写入 `last_review_result.json`）
</cli_commands>

<draft_schema>
`draft.json` 严格遵循 `domain-ontology-design` + `domain-ontology-studio` 约定（不要填写 `iri` 或 `upstream_refs`）：
```json
{{
  "analysis": {{
    "scope": "本次 {domain_name} 行业通用本体 V0.1 覆盖范围与明确排除边界",
    "competency_questions": ["本体拟支撑回答的 3-5 个跨文献行业能力问题"],
    "modeling_decisions": ["上层通用骨架分层理由、工艺类别与一次工艺执行分离、属性与带单位指标目录分工、排除具体实例/型号的取舍记录"]
  }},
  "extraction_rules_addition": "{domain_name} 领域实例抽取补充规则（同时写入 domain-rules.txt，最多 8000 字）",
  "additions": {{
    "entity_types": [
      {{"code": "PascalCaseClass", "name": "精炼中文类名", "definition": "显式可复用工作定义", "parent": "父类code或顶层null", "module": "所属模块名"}}
    ],
    "relation_types": [
      {{"code": "camelCasePredicate", "name": "中文关系名", "definition": "有向语义与端点约束", "source": ["起点实体code"], "target": ["终点实体code"], "module": "领域关系"}}
    ],
    "properties": [
      {{"code": "camelCaseProp", "name": "中文属性名", "definition": "字面值或受控枚举含义", "owners": ["归属实体code"], "datatype": "xsd:string 或 enum:A|B|C", "module": "数据属性"}}
    ],
    "parameter_catalog": [
      {{"code": "camelCaseMetric", "name": "中文参数或指标名", "definition": "操作定义与测量口径", "units": ["原文quote中有明确依据的物理单位，无量纲填1，禁填enum:..."], "module": "参数与指标目录"}}
    ]
  }},
  "evidence": [
    {{
      "code": "顶层抽象骨架code（仅限最上层通用抽象类或基础骨架关系，总数不超过10-12项）",
      "source_id": "S0",
      "quote": "依据 materials-kg-method 与 domain-ontology-studio 设立对象/活动/执行/设备/表征/规范顶层通用语义骨架，统一承接领域子类。",
      "modeling_reason": "作为行业通用本体最上层抽象分类锚点，支撑跨工序知识组织"
    }},
    {{
      "code": "领域实证词项code（所有具体领域子类、关系、属性及 100% 的 parameter_catalog 指标）",
      "source_id": "literature-manifest中的source_id",
      "quote": "从 sources/*.md 原文中逐字连续复制的最短独立支撑原句（不含[¶n]前缀标记；指标 quote 必须含物理单位依据）",
      "modeling_reason": "该概念在原文中的语义角色及建模理由"
    }}
  ],
  "conflicts": []
}}
```
</draft_schema>

<completion_criteria>
1. 在一次 `bash` 中阅读三套原版 Skill 核心文档并查看 `ont summary` 与 `lit list`。
2. 文献准备：{paper_note}
3. 从零构建均衡、高信噪比的 `V0.1` 行业通用本体（上层通用骨架 + 四环节领域类树、有向关系、受控数据属性、带实证单位的参数指标目录）及非空 `domain-rules.txt`；具体试样编号、具体批次实例、单次数值或具体商用设备型号一律禁止建类。用 Python 核对每条实证 `quote` 在 `sources/*.md` 中 100% 连续逐字存在。
4. 运行 `python extraction_cli.py review-draft --draft draft.json` 并按反馈迭代收敛至 `"overall_approved": true`，确认 `studio_bundle/` 6 件套完整生成后输出简明总结完成任务。
</completion_criteria>
</context>
"""


def _prepare_freehand_extraction_agent(
    *,
    repo_root: Path,
    session_dir: Path,
    trace_dir: Path,
    data_dir: Path,
    corpus_dir: Path,
    bridge_port: int,
    bridge_token: str,
    runtime_llm: RuntimeLlmConfig,
    request_extra: dict[str, Any],
    max_turns: int = 38,
    max_cost_usd: float = 1.5,
    bash_timeout_s: int = 90,
    extra_deny_paths: list[Path] | None = None,
) -> fh_agent.Agent:
    """Create a `freehand_runtime` Agent with untouched `prompt.md` and Seatbelt `bash` as the sole tool."""
    session_dir.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)
    prompt_sha = assert_freehand_prompt_untouched()
    shutil.copyfile(FREEHAND_PROMPT_MD_PATH, session_dir / "prompt.md")
    if hashlib.sha256((session_dir / "prompt.md").read_bytes()).hexdigest() != prompt_sha:
        raise RuntimeError("Copied session prompt.md SHA-256 mismatch!")

    cfg = {
        "model": runtime_llm.model,
        "api_base": runtime_llm.base_url or "",
        "provider": fh_providers.CHAT,
        "api_key_env": "ONTOLOGY_LLM_API_KEY",
        "auth": "api_key",
        "stream": True,
        "prompt_cache_key": True,
        "reasoning_effort": None,
        "send_reasoning": False,
        "request_extra": request_extra,
        "max_output_tokens": 16384,
        "parallel_tool_calls": True,
        "keep_reasoning_items": False,
        "compaction": {
            "enabled": True,
            "threshold_tokens": None,
            "reserve_tokens": 0,
            "keep_recent_tokens": 24000,
        },
        "workdir": str(session_dir.resolve()),
        "bash_timeout_s": bash_timeout_s,
        "tool_output_max_chars": 40000,
        "status_line": True,
        "max_turns": max_turns,
        "max_cost_usd": max_cost_usd,
        "pricing_per_token": _resolve_pricing_per_token(runtime_llm),
        "context_window": runtime_llm.context_window,
        "retry_budget_s": 45.0,
        "request_max_retries": 4,
        "stream_max_retries": 4,
        "unbounded_connection_retries": False,
    }
    (session_dir / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    agent = fh_agent.Agent(root=session_dir)
    agent.trace = fh_trace.Trace(trace_dir)
    agent.log_to_stderr = False
    agent.start()
    agent.extra_tools = []
    agent.bash_argv_wrapper = make_extraction_freehand_bash_wrapper(
        repo_root=repo_root,
        session_dir=session_dir,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        trace_dir=agent.trace.dir,
        extra_deny_paths=extra_deny_paths,
    )
    secret_key = runtime_llm.api_key
    agent.credentials = lambda force_refresh=False: (secret_key, "api_key")  # type: ignore[method-assign]
    return agent


def _extract_clean_verbatim_quotes_from_workspace(
    workspace_dir: Path, count: int = 3
) -> tuple[str, list[str]]:
    """Extract clean verbatim sentences from the first mounted `[¶n]` Markdown document for deterministic stub runs."""
    manifest_path = workspace_dir / "literature-manifest.json"
    if manifest_path.is_file():
        manifest = LiteratureAlignmentManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
        for ent in manifest.entries:
            if ent.inclusion_status == "included" and ent.parsed_rel_path:
                md_file = workspace_dir / ent.parsed_rel_path
                if md_file.is_file():
                    doc = parse_structured_markdown(
                        md_file.read_text(encoding="utf-8"), source_id=ent.source_id
                    )
                    quotes: list[str] = []
                    for blk in doc.blocks:
                        txt = blk.text.strip()
                        if len(txt) >= 20:
                            # Pick first clean sentence or bounded substring inside the single paragraph
                            sent = txt.split(". ")[0].strip()
                            if len(sent) < 18:
                                sent = txt[: min(140, len(txt))].strip()
                            elif not sent.endswith(".") and f"{sent}." in txt:
                                sent = f"{sent}."
                            if sent and sent in txt and sent not in quotes:
                                quotes.append(sent)
                            if len(quotes) >= count:
                                break
                    if quotes:
                        while len(quotes) < count:
                            quotes.append(quotes[0])
                        return ent.source_id, quotes

    # Synthesize a valid OA stub JATS XML & parsed markdown if stub job started with 0 local papers
    raw_dir = workspace_dir / "raw_fetched"
    sources_dir = workspace_dir / "sources"
    raw_dir.mkdir(parents=True, exist_ok=True)
    sources_dir.mkdir(parents=True, exist_ok=True)
    stub_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<article article-type="research-article"><front><article-meta>'
        '<article-id pub-id-type="doi">10.3390/stub.2026.0101</article-id>'
        "<title-group><article-title>Thermal Processing Stage and Surface Microstructure Characterization</article-title></title-group>"
        "</article-meta></front><body>"
        "<sec><title>2. Experimental Processing</title>"
        "<p>Controlled thermal conditioning stage refines the precursor microstructure at 650 °C for 4 h under inert atmosphere.</p>"
        "<p>Secondary microstructure characterization evaluates surface layer uniformity and interfacial stability across specimens.</p>"
        "</sec></body></article>\n"
    ).encode("utf-8")
    sha = hashlib.sha256(stub_xml).hexdigest()
    sid = f"SRC_{sha[:10]}"
    xml_path = raw_dir / f"{sid}.xml"
    xml_path.write_bytes(stub_xml)
    md_content = (
        "# Thermal Processing Stage and Surface Microstructure Characterization\n\n"
        "## 2. Experimental Processing\n\n"
        "[¶1] Controlled thermal conditioning stage refines the precursor microstructure at 650 °C for 4 h under inert atmosphere.\n\n"
        "[¶2] Secondary microstructure characterization evaluates surface layer uniformity and interfacial stability across specimens.\n"
    )
    (sources_dir / f"{sid}.md").write_text(md_content, encoding="utf-8")
    manifest = LiteratureAlignmentManifest(
        domain_id="stub",
        baseline_version="0.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        summary={"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id=sid,
                code_number="STUB_OA_01",
                doi="10.3390/stub.2026.0101",
                inclusion_status="included",
                sha256=sha,
                corpus_rel_path=f"raw_fetched/{sid}.xml",
                parsed_rel_path=f"sources/{sid}.md",
                title="Thermal Processing Stage and Surface Microstructure Characterization",
                kind="research_article",
                reading_status="测试桩白名单开放文献全文解析完成",
                readable=True,
            )
        ],
    )
    manifest_path.write_text(
        json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    q1 = "Controlled thermal conditioning stage refines the precursor microstructure at 650 °C for 4 h under inert atmosphere."
    q2 = "Secondary microstructure characterization evaluates surface layer uniformity and interfacial stability across specimens."
    return sid, [q1, q2, q1]


def _build_stub_draft_payload(
    *,
    baseline_bundle: OntologyBundle,
    topic: str,
    source_id: str,
    quotes: list[str],
    suffix: str,
) -> dict[str, Any]:
    """Build a deterministic, contract-valid multi-term draft citing verbatim `quotes` from `source_id`."""
    is_cold = len(baseline_bundle.entity_types) == 0
    parent_code: str | None = None
    if not is_cold:
        active_ents = [
            e for e in baseline_bundle.entity_types if e.lifecycle_status != "deprecated"
        ]
        roots = [e for e in active_ents if not e.parent]
        parent_code = (roots[0].code if roots else active_ents[0].code) if active_ents else None

    tag = re.sub(r"[^A-Za-z0-9]", "", suffix)[:6].capitalize() or "A1"
    c_stage = f"ThermalConditioningStage{tag}"
    c_sub = f"ControlledAtmosphereStep{tag}"
    c_char = f"InterfacialLayerInspection{tag}"
    r_eval = f"evaluatesConditionedStage{tag}"

    entity_types: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    if is_cold:
        root_code = "ManufacturingActivityRoot"
        entity_types.append(
            {
                "code": root_code,
                "name": "制造与工艺活动",
                "definition": "行业通用本体顶层工艺与检测活动抽象分类根节点。",
                "parent": None,
                "module": "通用骨架",
            }
        )
        evidence.append(
            {
                "code": root_code,
                "source_id": "S0",
                "quote": "依据 materials-kg-method 与 domain-ontology-studio 设立顶层工艺与表征活动公共语义骨架。",
                "modeling_reason": "冷启动顶层通用分类骨架锚点",
            }
        )
        parent_code = root_code

    entity_types.extend(
        [
            {
                "code": c_stage,
                "name": f"受控热调质工序{tag}",
                "definition": "在受控气氛与温度制度下调控中间产物组织结构的通用热处理工序类别。",
                "parent": parent_code,
                "module": "工艺过程",
            },
            {
                "code": c_sub,
                "name": f"惰性气氛恒温段{tag}",
                "definition": "受控热调质工序中维持特定保护气氛与保温制度的子工序阶段。",
                "parent": c_stage,
                "module": "工艺过程",
            },
            {
                "code": c_char,
                "name": f"界面层均匀性表征{tag}",
                "definition": "针对热处理后材料表面或界面层均匀性与稳定性的显微表征活动类别。",
                "parent": parent_code,
                "module": "表征与检测",
            },
        ]
    )
    relation_types = [
        {
            "code": r_eval,
            "name": f"表征关联工序{tag}",
            "definition": "连接界面层表征活动与所评估的受控热调质工序。",
            "source": [c_char],
            "target": [c_stage],
            "module": "领域关系",
        }
    ]
    evidence.extend(
        [
            {
                "code": c_stage,
                "source_id": source_id,
                "quote": quotes[0],
                "modeling_reason": "原文明确描述受控热调质工序对组织结构的调控作用，提炼为可复用工序类",
            },
            {
                "code": c_sub,
                "source_id": source_id,
                "quote": quotes[0],
                "modeling_reason": "作为受控热调质工序下的具体气氛恒温子阶段建模",
            },
            {
                "code": c_char,
                "source_id": source_id,
                "quote": quotes[1],
                "modeling_reason": "原文将该表面/界面层均匀性检验作为独立表征环节，提炼为表征活动类",
            },
            {
                "code": r_eval,
                "source_id": source_id,
                "quote": quotes[1],
                "modeling_reason": "建立表征活动对目标热调质工序的有向关联约束",
            },
        ]
    )

    return {
        "analysis": {
            "scope": f"围绕议题「{topic[:80]}」提取可复用工序与表征概念增量（排除具体样品编号与单次实测值）",
            "competency_questions": [
                "受控热调质工序包含哪些关键子阶段？",
                "界面层均匀性表征如何关联上游热调质工序？",
            ],
            "modeling_decisions": [
                "复用基线顶层活动父类，仅新增缺失的受控热调质工序与界面表征概念",
                "排除单次实验温度数值与具体样品批次，保持 TBox 类型纯净度",
            ],
        },
        "extraction_rules_addition": (
            f"{baseline_bundle.domain_name} 领域补充抽取规则：区分工艺类别与单次工艺执行参数，禁止将样品批号建为实体类。"
            if is_cold
            else ""
        ),
        "additions": {
            "entity_types": entity_types,
            "relation_types": relation_types,
            "properties": [],
            "parameter_catalog": [],
        },
        "evidence": evidence,
        "conflicts": ["细粒度气氛流量参数是否独立纳入下一版指标目录待领域负责人确认"],
    }


class ExtractionJobManager:
    """Process-wide coordinator enforcing the global single-instance mutex lock (`.workbench/extraction.lock`)."""

    def __init__(self) -> None:
        self._mutex = threading.Lock()
        self._active_job_id: str | None = None
        self._active_data_dir: Path | None = None
        self._lock_fd: int | None = None
        self._cancel_event: threading.Event | None = None
        self._active_agent: fh_agent.Agent | None = None
        self._active_bridge: ExtractionLoopbackBridge | None = None
        self._active_snapshot: dict[str, Any] | None = None
        self._worker_thread: threading.Thread | None = None

    @staticmethod
    def _jobs_root(data_dir: Path) -> Path:
        return data_dir / ".workbench" / "extraction_jobs"

    @staticmethod
    def _job_dir(data_dir: Path, job_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", job_id or ""):
            raise ValueError(f"非法任务 ID: {job_id!r}")
        return ExtractionJobManager._jobs_root(data_dir) / job_id

    @staticmethod
    def _lock_file_path(data_dir: Path) -> Path:
        return data_dir / ".workbench" / "extraction.lock"

    def _write_job_state(self, data_dir: Path, job_doc: dict[str, Any]) -> None:
        jdir = self._job_dir(data_dir, str(job_doc["job_id"]))
        jdir.mkdir(parents=True, exist_ok=True)
        jfile = jdir / "job.json"
        tmp = jfile.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(job_doc, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp.replace(jfile)

    def _read_lock_metadata(self, data_dir: Path) -> dict[str, Any]:
        lpath = self._lock_file_path(data_dir)
        if lpath.is_file():
            try:
                raw = lpath.read_text(encoding="utf-8").strip()
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        return data
            except Exception:  # noqa: BLE001
                pass
        return {}

    def _acquire_global_lock(self, data_dir: Path, job_meta: dict[str, Any]) -> None:
        """Acquire both in-process mutex and non-blocking OS `flock` on `.workbench/extraction.lock`."""
        with self._mutex:
            if self._active_job_id is not None and self._active_snapshot is not None:
                raise ExtractionLockConflictError(dict(self._active_snapshot))

            lpath = self._lock_file_path(data_dir)
            lpath.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(lpath), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                os.close(fd)
                running = self._read_lock_metadata(data_dir) or {
                    "job_id": "external-locked-job",
                    "domain_id": "unknown",
                    "topic": "另一进程正在执行在线抽取任务",
                    "stage": "running",
                }
                raise ExtractionLockConflictError(running) from exc

            lock_payload = {
                "job_id": job_meta["job_id"],
                "domain_id": job_meta["domain_id"],
                "domain_name": job_meta["domain_name"],
                "mode": job_meta["mode"],
                "topic": job_meta["topic"],
                "stage": job_meta["stage"],
                "pid": os.getpid(),
                "started_at": job_meta["created_at"],
            }
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, (json.dumps(lock_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            os.fsync(fd)

            self._lock_fd = fd
            self._active_job_id = str(job_meta["job_id"])
            self._active_data_dir = data_dir.resolve()
            self._cancel_event = threading.Event()
            self._active_snapshot = json.loads(json.dumps(job_meta))

    def _release_global_lock(self, job_id: str) -> None:
        with self._mutex:
            if self._active_job_id != job_id:
                return
            fd = self._lock_fd
            data_dir = self._active_data_dir
            self._lock_fd = None
            self._active_job_id = None
            self._active_data_dir = None
            self._cancel_event = None
            self._active_agent = None
            self._active_bridge = None
            self._active_snapshot = None
            if fd is not None:
                try:
                    os.ftruncate(fd, 0)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                finally:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            if data_dir is not None:
                lpath = self._lock_file_path(data_dir)
                try:
                    lpath.unlink(missing_ok=True)
                except OSError:
                    pass

    def acquire_external_turn_lock(self, data_dir: Path, lock_meta: dict[str, Any]) -> None:
        """Acquire the global single-instance extraction lock for a multi-turn session execution turn (or raise 409)."""
        self._acquire_global_lock(data_dir, lock_meta)

    def update_external_turn_lock(
        self,
        data_dir: Path,
        lock_id: str,
        *,
        stage: str,
        stage_label: str,
    ) -> None:
        """Update active stage metadata on the held global extraction lock."""
        def _upd(snap: dict[str, Any]) -> None:
            snap["stage"] = stage
            snap["stage_label"] = stage_label

        self._mutate_active_job(data_dir, lock_id, _upd, persist=False)

    def release_external_turn_lock(self, lock_id: str) -> None:
        """Release the global single-instance extraction lock held by a multi-turn session execution turn."""
        self._release_global_lock(lock_id)

    def get_active_job_summary(self, data_dir: Path) -> dict[str, Any] | None:
        with self._mutex:
            if self._active_snapshot is not None:
                return json.loads(json.dumps(self._active_snapshot))
        lpath = self._lock_file_path(data_dir)
        if not lpath.is_file():
            return None
        # Probe OS flock to detect and clean up stale lock metadata after an unclean SIGKILL
        try:
            fd = os.open(str(lpath), os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                meta = self._read_lock_metadata(data_dir)
                return meta if meta.get("job_id") else None
            else:
                try:
                    os.ftruncate(fd, 0)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                lpath.unlink(missing_ok=True)
                return None
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
        except OSError:
            return None

    def get_job(self, data_dir: Path, job_id: str) -> dict[str, Any]:
        with self._mutex:
            if self._active_job_id == job_id and self._active_snapshot is not None:
                return json.loads(json.dumps(self._active_snapshot))
        jfile = self._job_dir(data_dir, job_id) / "job.json"
        if not jfile.is_file():
            raise FileNotFoundError(f"未找到抽取任务：{job_id}")
        return json.loads(jfile.read_text(encoding="utf-8"))

    def list_jobs(
        self, data_dir: Path, domain_id: str | None = None, limit: int = 25
    ) -> list[dict[str, Any]]:
        root = self._jobs_root(data_dir)
        jobs: list[dict[str, Any]] = []
        active_snap: dict[str, Any] | None = None
        with self._mutex:
            if self._active_snapshot is not None and (
                self._active_data_dir is None or self._active_data_dir == data_dir.resolve()
            ):
                active_snap = json.loads(json.dumps(self._active_snapshot))

        if root.is_dir():
            for entry in root.iterdir():
                jfile = entry / "job.json"
                if entry.is_dir() and jfile.is_file():
                    try:
                        doc = json.loads(jfile.read_text(encoding="utf-8"))
                        if active_snap and doc.get("job_id") == active_snap.get("job_id"):
                            doc = active_snap
                        if domain_id and doc.get("domain_id") != domain_id:
                            continue
                        jobs.append(doc)
                    except Exception:  # noqa: BLE001
                        continue
        if active_snap and not any(j.get("job_id") == active_snap.get("job_id") for j in jobs):
            if not domain_id or active_snap.get("domain_id") == domain_id:
                jobs.append(active_snap)
        jobs.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return jobs[: max(1, min(limit, 100))]

    def cancel_job(self, data_dir: Path, job_id: str) -> dict[str, Any]:
        """Cancel a running extraction job and ensure the global mutex lock is released."""
        worker: threading.Thread | None = None
        with self._mutex:
            is_active = self._active_job_id == job_id
            if is_active:
                if self._cancel_event is not None:
                    self._cancel_event.set()
                if self._active_agent is not None:
                    try:
                        self._active_agent.cancel()
                    except Exception:  # noqa: BLE001
                        pass
                if self._active_bridge is not None:
                    try:
                        self._active_bridge.stop()
                    except Exception:  # noqa: BLE001
                        pass
                worker = self._worker_thread

        if not is_active:
            doc = self.get_job(data_dir, job_id)
            return doc

        if worker is not None and worker.is_alive():
            worker.join(timeout=5.0)

        if worker is None or not worker.is_alive():
            self._release_global_lock(job_id)
        try:
            doc = self.get_job(data_dir, job_id)
        except FileNotFoundError:
            doc = {"job_id": job_id}
        if doc.get("status") in ("queued", "running"):
            now = utc_now_iso()
            doc["status"] = "cancelled"
            doc["stage"] = "cancelled"
            doc["stage_label"] = STAGE_LABELS["cancelled"]
            doc["finished_at"] = now
            doc.setdefault("progress_logs", []).append(
                f"[{now}] 用户已取消任务并释放全局抽取互斥锁。"
            )
            self._write_job_state(data_dir, doc)
        return doc

    def start_job(
        self,
        *,
        data_dir: Path,
        corpus_dir: Path,
        repo_root: Path,
        actor: ActorContext,
        mode: ExtractionMode,
        domain_id: str,
        domain_name: str | None = None,
        baseline_version: str | None = None,
        topic: str,
        scope_boundary: str = "",
        selected_source_ids: list[str] | None = None,
        selected_search_candidates: list[dict[str, Any]] | None = None,
        allow_auto_search: bool = True,
        draft_label: str | None = None,
        stub_mode: bool = False,
        stub_delay_ms: int | None = None,
    ) -> dict[str, Any]:
        """Validate inputs, acquire global single-instance mutex lock (or raise 409), and launch worker thread."""
        did = validate_domain_slug(domain_id)
        clean_topic = (topic or "").strip()
        if not clean_topic:
            raise ValueError("抽取议题（topic）不能为空。")

        use_stub = bool(stub_mode or _truthy_env("ONTOLOGY_LLM_OFFLINE"))
        effective_delay_ms = (
            int(stub_delay_ms)
            if stub_delay_ms is not None
            else (1200 if use_stub else 0)
        )

        if mode == "incremental":
            try:
                meta = read_domain_meta(data_dir, did)
            except FileNotFoundError as exc:
                raise FileNotFoundError(
                    f"增量抽取目标领域 {did!r} 不存在；若需新建领域请切换为冷启动（cold_start）模式。"
                ) from exc
            resolved_bver = (baseline_version or "").strip() or str(meta.get("head_version") or "")
            if meta.get("is_cold_start_draft") is True or resolved_bver == "0.0.0":
                raise ValueError(
                    f"领域 {did!r} 尚处于未批准发版的冷启动草稿态（0.0.0），请先批准发版或继续使用「新领域从零冷启动建本体」模式。"
                )
            baseline_bundle = read_release_bundle(data_dir, did, resolved_bver)
            resolved_dname = str(meta.get("display_name") or baseline_bundle.domain_name or did)
            effective_label = (draft_label or "").strip() or "V0.2"
        elif mode == "cold_start":
            existing_versions = [
                v for v in list_release_versions(data_dir, did) if v != "0.0.0"
            ]
            if existing_versions:
                raise ValueError(
                    f"领域 {did!r} 已存在正式发布版本 {existing_versions[-1]!r}，请改用「已有领域增量抽取」模式。"
                )
            resolved_dname = (domain_name or "").strip() or did
            resolved_bver = "0.0.0"
            baseline_bundle = build_empty_baseline_bundle(did, resolved_dname, "0.0.0")
            effective_label = (draft_label or "").strip() or "V0.1"
        else:
            raise ValueError(f"不支持的抽取模式：{mode!r}")

        sel_sids = [s.strip() for s in (selected_source_ids or []) if s and s.strip()]
        sel_cands = [c for c in (selected_search_candidates or []) if isinstance(c, dict)]
        if not sel_sids and not sel_cands and not allow_auto_search:
            raise ValueError(
                "未勾选任何库内或检索文献且已关闭 Agent 自主搜网：请至少勾选 1 篇可读文献，或允许 Agent 自主按 Skill 搜网拉文。"
            )

        domain_manifest = read_literature_manifest(data_dir, did)
        if sel_sids and domain_manifest is not None:
            by_sid = domain_manifest.entry_by_source_id_map()
            for sid in sel_sids:
                ent = by_sid.get(sid)
                if ent is None:
                    raise ValueError(f"所选文献 {sid!r} 不在领域 {did!r} 的文献清单中。")
                if ent.inclusion_status != "included":
                    raise ValueError(
                        f"所选文献 {sid!r} 状态为 {ent.inclusion_status!r}，禁止用于本体建模取证。"
                    )
                if not ent.readable or not ent.parsed_rel_path:
                    raise ValueError(
                        f"所选文献 {sid!r} 为不可读扫描件（unreadable_scan），无法提供逐字原文引句，请取消勾选该扫描件。"
                    )

        now = utc_now_iso()
        job_id = f"ext-{uuid.uuid4().hex[:10]}"
        job_doc: dict[str, Any] = {
            "job_id": job_id,
            "mode": mode,
            "stub_mode": use_stub,
            "domain_id": did,
            "domain_name": resolved_dname,
            "baseline_version": resolved_bver,
            "draft_label": effective_label,
            "topic": clean_topic,
            "scope_boundary": (scope_boundary or "").strip(),
            "allow_auto_search": bool(allow_auto_search),
            "selected_source_ids": sel_sids,
            "selected_search_candidates_count": len(sel_cands),
            "proposed_by": actor.name,
            "status": "running",
            "stage": "initializing",
            "stage_label": STAGE_LABELS["initializing"],
            "progress_logs": [
                f"[{now}] 已获取全局抽取互斥锁，启动 {('新领域冷启动' if mode == 'cold_start' else '增量建本体')} 任务 ({job_id})。"
            ],
            "searched_queries": [],
            "fetched_papers": [],
            "review_rounds": [],
            "metrics": {
                "turns": 0,
                "bash_calls": 0,
                "input_tokens": 0,
                "cached_tokens": 0,
                "cache_hit_rate_pct": 0.0,
                "output_tokens": 0,
                "elapsed_sec": 0.0,
                "cost_usd": 0.0,
                "model": "stub-deterministic" if use_stub else "",
            },
            "draft_id": None,
            "added_terms_count": 0,
            "error": None,
            "created_at": now,
            "started_at": now,
            "finished_at": None,
        }

        # Acquire global single-instance lock BEFORE spawning thread (raises ExtractionLockConflictError -> 409)
        self._acquire_global_lock(data_dir, job_doc)
        self._write_job_state(data_dir, job_doc)

        thread = threading.Thread(
            target=self._run_job_worker,
            name=f"extraction-job-{job_id}",
            daemon=True,
            kwargs={
                "job_id": job_id,
                "data_dir": data_dir.resolve(),
                "corpus_dir": corpus_dir.resolve(),
                "repo_root": repo_root.resolve(),
                "actor": actor,
                "mode": mode,
                "baseline_bundle": baseline_bundle,
                "domain_manifest": domain_manifest,
                "selected_source_ids": sel_sids,
                "selected_search_candidates": sel_cands,
                "allow_auto_search": bool(allow_auto_search),
                "use_stub": use_stub,
                "stub_delay_ms": effective_delay_ms,
            },
        )
        with self._mutex:
            self._worker_thread = thread
        thread.start()
        return job_doc

    def _mutate_active_job(
        self, data_dir: Path, job_id: str, mutator: Any, *, persist: bool = True
    ) -> dict[str, Any] | None:
        doc_to_write: dict[str, Any] | None = None
        with self._mutex:
            if self._active_job_id != job_id or self._active_snapshot is None:
                return None
            mutator(self._active_snapshot)
            doc_to_write = json.loads(json.dumps(self._active_snapshot))
            if self._lock_fd is not None:
                try:
                    lock_payload = {
                        "job_id": doc_to_write["job_id"],
                        "domain_id": doc_to_write["domain_id"],
                        "domain_name": doc_to_write["domain_name"],
                        "mode": doc_to_write["mode"],
                        "topic": doc_to_write["topic"],
                        "stage": doc_to_write["stage"],
                        "pid": os.getpid(),
                        "started_at": doc_to_write["started_at"],
                    }
                    os.ftruncate(self._lock_fd, 0)
                    os.lseek(self._lock_fd, 0, os.SEEK_SET)
                    os.write(
                        self._lock_fd,
                        (json.dumps(lock_payload, ensure_ascii=False) + "\n").encode("utf-8"),
                    )
                except OSError:
                    pass
        if persist and doc_to_write is not None:
            self._write_job_state(data_dir, doc_to_write)
        return doc_to_write

    def _is_cancelled(self, job_id: str) -> bool:
        with self._mutex:
            if self._active_job_id != job_id:
                return True
            return bool(self._cancel_event and self._cancel_event.is_set())

    def _run_job_worker(
        self,
        *,
        job_id: str,
        data_dir: Path,
        corpus_dir: Path,
        repo_root: Path,
        actor: ActorContext,
        mode: ExtractionMode,
        baseline_bundle: OntologyBundle,
        domain_manifest: LiteratureAlignmentManifest | None,
        selected_source_ids: list[str],
        selected_search_candidates: list[dict[str, Any]],
        allow_auto_search: bool,
        use_stub: bool,
        stub_delay_ms: int,
    ) -> None:
        t0 = time.monotonic()
        jdir = self._job_dir(data_dir, job_id)
        session_dir = jdir / "session"
        host_vault_dir = jdir / "host_vault"
        audit_dir = jdir / "bridge_audit"
        trace_dir = jdir / "calltrace"
        session_dir.mkdir(parents=True, exist_ok=True)
        host_vault_dir.mkdir(parents=True, exist_ok=True)
        sources_dir = session_dir / "sources"
        sources_dir.mkdir(parents=True, exist_ok=True)
        vault_sources_dir = host_vault_dir / "sources"
        vault_sources_dir.mkdir(parents=True, exist_ok=True)

        def _set_stage(stage_key: str, log_msg: str | None = None) -> None:
            def _apply(d: dict[str, Any]) -> None:
                d["stage"] = stage_key
                d["stage_label"] = STAGE_LABELS.get(stage_key, stage_key)
                d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
                if log_msg:
                    d["progress_logs"].append(f"[{utc_now_iso()}] {log_msg}")

            self._mutate_active_job(data_dir, job_id, _apply)

        try:
            # 1. Stage baseline ontology, domain rules, and sandbox CLI into isolated session workspace
            (session_dir / "baseline_ontology.json").write_text(
                json.dumps(export_kg_ontology_1(baseline_bundle), ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            (session_dir / "domain-rules.txt").write_text(
                (baseline_bundle.domain_rules or "") + "\n", encoding="utf-8"
            )
            shutil.copyfile(SANDBOX_CLI_SRC, session_dir / "extraction_cli.py")

            mounted_entries: list[LiteratureManifestEntry] = []
            if selected_source_ids and domain_manifest is not None:
                by_sid = domain_manifest.entry_by_source_id_map()
                ddir = domain_dir(data_dir, baseline_bundle.domain_id)
                for sid in selected_source_ids:
                    ent = by_sid.get(sid)
                    if ent is None or ent.inclusion_status != "included" or not ent.parsed_rel_path:
                        continue
                    src_md = data_dir / ent.parsed_rel_path
                    if not src_md.is_file():
                        src_md = ddir / ent.parsed_rel_path
                    if src_md.is_file():
                        shutil.copyfile(src_md, vault_sources_dir / f"{ent.source_id}.md")
                        shutil.copyfile(src_md, sources_dir / f"{ent.source_id}.md")
                        mounted_entries.append(
                            ent.model_copy(
                                update={"parsed_rel_path": f"sources/{ent.source_id}.md"}
                            )
                        )

            ws_manifest = LiteratureAlignmentManifest(
                domain_id=baseline_bundle.domain_id,
                baseline_version=baseline_bundle.version,
                generated_at=utc_now_iso(),
                summary={
                    "included": len(mounted_entries),
                    "excluded_pending_review": 0,
                    "unaligned": 0,
                    "unreadable_scan": 0,
                },
                entries=mounted_entries,
            )
            ws_manifest_json = (
                json.dumps(ws_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2)
                + "\n"
            )
            (host_vault_dir / "literature-manifest.json").write_text(
                ws_manifest_json, encoding="utf-8"
            )
            (session_dir / "literature-manifest.json").write_text(
                ws_manifest_json, encoding="utf-8"
            )

            if self._is_cancelled(job_id):
                raise InterruptedError("Cancelled before fetching papers")

            # 2. Fetch any user-selected online search candidate papers via whitelisted fetcher
            if selected_search_candidates and not use_stub:
                _set_stage(
                    "fetching_papers",
                    f"正在从学术白名单拉取网页端勾选的 {len(selected_search_candidates)} 篇候选文献全文…",
                )
                for cand in selected_search_candidates:
                    if self._is_cancelled(job_id):
                        raise InterruptedError("Cancelled while fetching papers")
                    f_res = fetch_academic_fulltext(
                        workspace_dir=session_dir,
                        vault_dir=host_vault_dir,
                        domain_manifest=domain_manifest,
                        domain_id=baseline_bundle.domain_id,
                        baseline_version=baseline_bundle.version,
                        pmcid=cand.get("pmcid"),
                        doi=cand.get("doi"),
                        arxiv_id=cand.get("arxiv_id"),
                        pdf_url=cand.get("oa_pdf_url"),
                    )

                    def _log_cand(d: dict[str, Any], r: dict[str, Any] = f_res, c: dict[str, Any] = cand) -> None:
                        if r.get("ok"):
                            d["fetched_papers"].append(
                                {
                                    "source_id": r["source_id"],
                                    "title": r.get("title"),
                                    "doi": r.get("doi"),
                                    "pmcid": r.get("pmcid"),
                                    "format": r.get("format"),
                                    "block_count": r.get("block_count"),
                                    "archived_to_domain": False,
                                }
                            )
                            d["progress_logs"].append(
                                f"[{utc_now_iso()}] 已核验并解析文献 {r['source_id']}（{r.get('title', '')[:50]}，{r.get('block_count')} 段）。"
                            )
                        else:
                            d["progress_logs"].append(
                                f"[{utc_now_iso()}] 候选文献 {c.get('doi') or c.get('title', '')[:40]} 全文未取得：{r.get('error')}"
                            )

                    self._mutate_active_job(data_dir, job_id, _log_cand)

            snap = self.get_job(data_dir, job_id)
            topic_str = str(snap["topic"])
            boundary_str = str(snap.get("scope_boundary") or "")
            full_topic_prompt = (
                f"{topic_str}\n范围与排除边界：{boundary_str}" if boundary_str else topic_str
            )

            # 3. Execute either deterministic E2E stub flow or full Seatbelt FreeHand + Loopback Bridge flow
            final_auto_review: dict[str, Any] | None = None

            if use_stub:
                _set_stage(
                    "running_freehand",
                    "正在执行测试桩建本体抽取与原句对齐…",
                )
                remaining_ms = max(0, stub_delay_ms)
                while remaining_ms > 0:
                    if self._is_cancelled(job_id):
                        raise InterruptedError("Cancelled during stub run")
                    step_ms = min(50, remaining_ms)
                    time.sleep(step_ms / 1000.0)
                    remaining_ms -= step_ms

                sid_used, quotes_used = _extract_clean_verbatim_quotes_from_workspace(
                    host_vault_dir, count=3
                )
                stub_draft = _build_stub_draft_payload(
                    baseline_bundle=baseline_bundle,
                    topic=topic_str,
                    source_id=sid_used,
                    quotes=quotes_used,
                    suffix=job_id[-4:],
                )
                (session_dir / "draft.json").write_text(
                    json.dumps(stub_draft, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                if mode == "cold_start" and stub_draft.get("extraction_rules_addition"):
                    (session_dir / "domain-rules.txt").write_text(
                        str(stub_draft["extraction_rules_addition"]) + "\n",
                        encoding="utf-8",
                    )

                _set_stage(
                    "structural_gate_and_review",
                    "正在执行 StructuralGate（G01–G10 + G09 逐字校验）与 Studio 6 件套编译…",
                )
                offline_llm = RuntimeLlmConfig(online=False, mode="offline", source="stub")
                eval_res = evaluate_and_review_draft(
                    workspace_dir=session_dir,
                    vault_dir=host_vault_dir,
                    domain_manifest=domain_manifest,
                    draft_rel_path="draft.json",
                    baseline_bundle=baseline_bundle,
                    topic_prompt=full_topic_prompt,
                    runtime_llm=offline_llm,
                    run_llm_review=False,
                    llm_review_round_index=1,
                )
                if not eval_res.get("overall_approved"):
                    raise RuntimeError(
                        f"测试桩草稿未通过确定性结构门禁：{eval_res.get('deterministic_gate') or eval_res.get('error')}"
                    )
                final_auto_review = eval_res.get("auto_review")

                def _record_stub_metrics(d: dict[str, Any]) -> None:
                    d["review_rounds"].append(
                        {
                            "round": 1,
                            "stage": eval_res.get("stage"),
                            "added_count": eval_res.get("added_count", 0),
                            "deterministic_passed": True,
                            "auto_review_approved": True,
                            "issues_count": 0,
                            "reason": (final_auto_review or {}).get("reason", ""),
                        }
                    )
                    d["metrics"].update(
                        {
                            "turns": 2,
                            "bash_calls": 2,
                            "input_tokens": 1200,
                            "cached_tokens": 800,
                            "cache_hit_rate_pct": 66.67,
                            "output_tokens": 350,
                            "elapsed_sec": round(time.monotonic() - t0, 2),
                            "cost_usd": 0.0,
                            "model": "stub-deterministic",
                        }
                    )

                self._mutate_active_job(data_dir, job_id, _record_stub_metrics)
            else:
                runtime_llm, request_extra = resolve_extraction_llm(data_dir)
                if not runtime_llm.online or not runtime_llm.api_key or not runtime_llm.base_url:
                    raise RuntimeError(
                        "当前未配置可用的在线大模型 API 通道（请检查 WORKBENCH_LLM_* 或 ~/.pi/agent/models.json）。"
                    )

                max_llm_rounds = 3 if mode == "cold_start" else 2

                def _on_bridge_event(ev_kind: str, payload: dict[str, Any]) -> None:
                    def _apply_ev(d: dict[str, Any]) -> None:
                        d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
                        if ev_kind == "lit_search":
                            d["stage"] = "searching_papers"
                            d["stage_label"] = STAGE_LABELS["searching_papers"]
                            d["searched_queries"].append(payload)
                            d["progress_logs"].append(
                                f"[{utc_now_iso()}] 四源学术检索「{payload.get('query', '')[:50]}」：去重召回 {payload.get('deduplicated_count', 0)} 篇（{payload.get('elapsed_ms', 0)}ms）。"
                            )
                        elif ev_kind == "lit_fetch":
                            d["stage"] = "fetching_papers"
                            d["stage_label"] = STAGE_LABELS["fetching_papers"]
                            res_f = payload.get("result") or {}
                            if res_f.get("ok"):
                                d["fetched_papers"].append(
                                    {
                                        "source_id": res_f.get("source_id"),
                                        "title": res_f.get("title"),
                                        "doi": res_f.get("doi"),
                                        "pmcid": res_f.get("pmcid"),
                                        "format": res_f.get("format"),
                                        "block_count": res_f.get("block_count"),
                                        "archived_to_domain": False,
                                    }
                                )
                                d["progress_logs"].append(
                                    f"[{utc_now_iso()}] 拉取并解析开放全文 {res_f.get('source_id')}（{res_f.get('format', '').upper()}，{res_f.get('block_count', 0)} 段）。"
                                )
                            else:
                                d["progress_logs"].append(
                                    f"[{utc_now_iso()}] 全文拉取遇阻即停：{res_f.get('error', '')[:120]}"
                                )
                        elif ev_kind == "review_draft":
                            d["stage"] = "structural_gate_and_review"
                            d["stage_label"] = STAGE_LABELS["structural_gate_and_review"]
                            ar = payload.get("auto_review") or {}
                            det_ok = bool((payload.get("deterministic_gate") or {}).get("passed"))
                            d["review_rounds"].append(
                                {
                                    "round": payload.get("round"),
                                    "stage": payload.get("stage"),
                                    "convergence_mode": payload.get("convergence_mode"),
                                    "added_count": payload.get("added_count", 0),
                                    "deterministic_passed": det_ok,
                                    "auto_review_approved": bool(payload.get("overall_approved")),
                                    "issues_count": len(ar.get("issues") or []),
                                    "reason": str(ar.get("reason") or "")[:240],
                                }
                            )
                            d["progress_logs"].append(
                                f"[{utc_now_iso()}] 第 {payload.get('round')} 轮草稿门禁与复核（{payload.get('added_count', 0)} 项）："
                                f"确定性门禁={'通过' if det_ok else '拦截'}，总评={'通过' if payload.get('overall_approved') else '待返修'}。"
                            )

                    self._mutate_active_job(data_dir, job_id, _apply_ev)

                bridge = ExtractionLoopbackBridge(
                    workspace_dir=session_dir,
                    vault_dir=host_vault_dir,
                    audit_dir=audit_dir,
                    baseline_bundle=baseline_bundle,
                    topic_prompt=full_topic_prompt,
                    runtime_llm=runtime_llm,
                    request_extra=request_extra,
                    domain_manifest=domain_manifest,
                    allow_auto_search=allow_auto_search,
                    max_llm_review_rounds=max_llm_rounds,
                    on_event=_on_bridge_event,
                )
                port = bridge.start()
                with self._mutex:
                    self._active_bridge = bridge

                try:
                    max_turns = 56 if mode == "cold_start" else 34
                    agent = _prepare_freehand_extraction_agent(
                        repo_root=repo_root,
                        session_dir=session_dir,
                        trace_dir=trace_dir,
                        data_dir=data_dir,
                        corpus_dir=corpus_dir,
                        bridge_port=port,
                        bridge_token=bridge.token,
                        runtime_llm=runtime_llm,
                        request_extra=request_extra,
                        max_turns=max_turns,
                        extra_deny_paths=[host_vault_dir, audit_dir],
                    )
                    with self._mutex:
                        self._active_agent = agent

                    def _sync_agent_metrics(ev_kind: str, _data: dict[str, Any]) -> None:
                        if ev_kind not in ("model_call", "tool_end"):
                            return

                        def _upd_m(d: dict[str, Any]) -> None:
                            in_tok = int(agent.meta.get("input_tokens") or 0)
                            cached_tok = int(agent.meta.get("cached_tokens") or 0)
                            out_tok = int(agent.meta.get("output_tokens") or 0)
                            hit_pct = round((cached_tok / in_tok) * 100.0, 2) if in_tok > 0 else 0.0
                            if d["stage"] not in (
                                "searching_papers",
                                "fetching_papers",
                                "structural_gate_and_review",
                            ) or ev_kind == "model_call":
                                d["stage"] = "running_freehand"
                                d["stage_label"] = STAGE_LABELS["running_freehand"]
                            d["metrics"].update(
                                {
                                    "turns": int(agent.meta.get("turn") or 0),
                                    "bash_calls": int(agent.meta.get("bash_calls") or 0),
                                    "input_tokens": in_tok,
                                    "cached_tokens": cached_tok,
                                    "cache_hit_rate_pct": hit_pct,
                                    "output_tokens": out_tok,
                                    "elapsed_sec": round(time.monotonic() - t0, 2),
                                    "cost_usd": round(float(agent.meta.get("cost_usd") or 0.0), 6),
                                    "model": f"{runtime_llm.provider_id or 'custom'}:{runtime_llm.model}",
                                }
                            )

                        self._mutate_active_job(data_dir, job_id, _upd_m)

                    agent.observer = _sync_agent_metrics
                    current_ws_manifest = LiteratureAlignmentManifest.model_validate_json(
                        (host_vault_dir / "literature-manifest.json").read_text(encoding="utf-8")
                    )
                    has_papers = len(current_ws_manifest.entries) > 0

                    if mode == "cold_start":
                        first_msg = build_cold_start_first_message(
                            domain_name=baseline_bundle.domain_name,
                            baseline_version=baseline_bundle.version,
                            topic=topic_str,
                            scope_boundary=boundary_str,
                            has_mounted_papers=has_papers,
                            allow_auto_search=allow_auto_search,
                        )
                    else:
                        first_msg = build_incremental_first_message(
                            domain_name=baseline_bundle.domain_name,
                            baseline_version=baseline_bundle.version,
                            topic=topic_str,
                            scope_boundary=boundary_str,
                            has_mounted_papers=has_papers,
                            allow_auto_search=allow_auto_search,
                        )

                    _set_stage(
                        "running_freehand",
                        f"已启动 FreeHand 沙箱建本体代理（模型：{runtime_llm.model}，公网已阻断，仅开放本地受控桥 127.0.0.1:{port}）。",
                    )
                    fh_status, _final_reply = agent.submit(first_msg)
                    _sync_agent_metrics("tool_end", {})

                    if self._is_cancelled(job_id) or fh_status == "cancelled":
                        raise InterruptedError("Cancelled during FreeHand execution")

                    approved_rounds = [
                        r for r in bridge.review_calls if r.get("overall_approved")
                    ]
                    if (
                        not approved_rounds
                        and not (session_dir / "draft.json").is_symlink()
                        and (session_dir / "draft.json").is_file()
                    ):
                        # Run one final review-draft attempt if Agent wrote draft.json on its final turn
                        fallback_res = evaluate_and_review_draft(
                            workspace_dir=session_dir,
                            vault_dir=host_vault_dir,
                            domain_manifest=domain_manifest,
                            draft_rel_path="draft.json",
                            baseline_bundle=baseline_bundle,
                            topic_prompt=full_topic_prompt,
                            runtime_llm=runtime_llm,
                            request_extra=request_extra,
                            llm_review_round_index=max_llm_rounds,
                            max_llm_review_rounds=max_llm_rounds,
                        )
                        if fallback_res.get("overall_approved"):
                            approved_rounds.append(fallback_res)

                    approved_studio_dir = host_vault_dir / "approved_studio_bundle"
                    if not approved_rounds or not (approved_studio_dir / "ontology.json").is_file():
                        last_err_hint = ""
                        if bridge.review_calls:
                            last_r = bridge.review_calls[-1]
                            last_err_hint = json.dumps(
                                last_r.get("deterministic_gate") or last_r.get("error") or {},
                                ensure_ascii=False,
                            )[:400]
                        raise RuntimeError(
                            f"FreeHand 结束时未产出通过门禁的 studio_bundle（状态：{fh_status}）。{last_err_hint}"
                        )
                    final_auto_review = approved_rounds[-1].get("auto_review")
                finally:
                    bridge.stop()

            if self._is_cancelled(job_id):
                raise InterruptedError("Cancelled prior to import")

            # 4. Archive newly fetched & actually cited OA papers from host_vault_dir, then import approved studio bundle
            _set_stage(
                "packaging_and_importing",
                "正在归档实际引用开放全文并导入生成待审草稿包（draft_for_audit）…",
            )
            studio_dir = host_vault_dir / "approved_studio_bundle"
            notes_path = studio_dir / "modeling-notes.json"
            cited_sids: set[str] = set()
            if notes_path.is_file():
                notes_doc = json.loads(notes_path.read_text(encoding="utf-8"))
                for t_entry in (notes_doc.get("terms") or {}).values():
                    if isinstance(t_entry, dict):
                        for ev in t_entry.get("evidence") or []:
                            if isinstance(ev, dict):
                                sid_val = str(ev.get("source_id") or "").strip()
                                if sid_val and sid_val != "S0":
                                    cited_sids.add(sid_val)

            if self._is_cancelled(job_id):
                raise InterruptedError("Cancelled prior to cold-start baseline setup")
            if mode == "cold_start":
                ensure_cold_start_domain_baseline(
                    data_dir=data_dir,
                    domain_id=baseline_bundle.domain_id,
                    domain_name=baseline_bundle.domain_name,
                    actor=actor,
                    baseline_version="0.0.0",
                )

            if self._is_cancelled(job_id):
                raise InterruptedError("Cancelled prior to paper archival")
            archived_entries = archive_cited_workspace_papers(
                workspace_dir=host_vault_dir,
                cited_source_ids=cited_sids,
                data_dir=data_dir,
                corpus_dir=corpus_dir,
                domain_id=baseline_bundle.domain_id,
                baseline_version=baseline_bundle.version,
            )
            archived_sids = {e["source_id"] for e in archived_entries}

            if self._is_cancelled(job_id):
                raise InterruptedError("Cancelled prior to draft import")
            latest_snap = self.get_job(data_dir, job_id)
            draft_id = f"draft-{job_id}"
            import_res = import_draft_from_path(
                data_dir=data_dir,
                domain_id=baseline_bundle.domain_id,
                source_path=studio_dir,
                actor=actor,
                options=DraftImportOptions(
                    import_mode="subgraph_upsert",
                    draft_id=draft_id,
                    title=topic_str[:90],
                    draft_label=str(latest_snap.get("draft_label") or ("V0.1" if mode == "cold_start" else "V0.2")),
                    baseline_version=baseline_bundle.version,
                    domain_name=baseline_bundle.domain_name,
                    generation_mode="online_extraction",
                    auto_review=final_auto_review,
                ),
            )
            added_count = sum(1 for e in import_res.patch.entries if e.op == "add")

            def _mark_succeeded(d: dict[str, Any]) -> None:
                now_done = utc_now_iso()
                d["status"] = "succeeded"
                d["stage"] = "completed"
                d["stage_label"] = STAGE_LABELS["completed"]
                d["draft_id"] = import_res.draft.draft_id
                d["draft_label"] = import_res.draft.draft_label
                d["added_terms_count"] = added_count
                d["finished_at"] = now_done
                d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
                for fp in d["fetched_papers"]:
                    if fp.get("source_id") in archived_sids:
                        fp["archived_to_domain"] = True
                d["progress_logs"].append(
                    f"[{now_done}] 已生成待审草稿 `{import_res.draft.draft_id}`（新增 {added_count} 项，归档新引文献 {len(archived_sids)} 篇，状态：draft_for_audit）。"
                )

            self._mutate_active_job(data_dir, job_id, _mark_succeeded)
        except InterruptedError:
            def _mark_cancelled(d: dict[str, Any]) -> None:
                now_c = utc_now_iso()
                d["status"] = "cancelled"
                d["stage"] = "cancelled"
                d["stage_label"] = STAGE_LABELS["cancelled"]
                d["finished_at"] = now_c
                d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
                d["progress_logs"].append(f"[{now_c}] 抽取任务已取消并释放互斥锁。")

            self._mutate_active_job(data_dir, job_id, _mark_cancelled)
        except Exception as exc:  # noqa: BLE001
            err_msg = f"{type(exc).__name__}: {exc}"

            def _mark_failed(d: dict[str, Any]) -> None:
                now_f = utc_now_iso()
                d["status"] = "failed"
                d["stage"] = "failed"
                d["stage_label"] = STAGE_LABELS["failed"]
                d["error"] = err_msg
                d["finished_at"] = now_f
                d["metrics"]["elapsed_sec"] = round(time.monotonic() - t0, 2)
                d["progress_logs"].append(f"[{now_f}] 抽取任务异常终止：{err_msg}")

            self._mutate_active_job(data_dir, job_id, _mark_failed)
        finally:
            self._release_global_lock(job_id)


extraction_job_manager = ExtractionJobManager()
