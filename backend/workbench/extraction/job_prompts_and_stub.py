"""Single-instance mutex lock and asynchronous FreeHand online ontology extraction job manager (EXTRACTION-SPEC §6, §8)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any, Literal

import httpx

from workbench.extraction.builder_native_tools import (
    DRAFT_EDIT_TOOL_NAME,
    VALIDATE_DRAFT_TOOL_NAME,
    draft_edit_tool_spec,
    make_freehand_draft_edit_handler,
    make_freehand_validate_draft_handler,
    validate_draft_tool_spec,
)
from workbench.extraction.sandbox import make_extraction_freehand_bash_wrapper
from workbench.extraction.skills_registry import (
    FREEHAND_PROMPT_MD_PATH,
    assert_freehand_prompt_untouched,
    get_vendored_skill_doc_paths,
    mount_readonly_skills_into_workspace,
)
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
)
from workbench.meta_schema.verbatim_matcher import parse_structured_markdown
from workbench.qa_engine.freehand_adapter import _resolve_pricing_per_token
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import calltrace as fh_trace
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.graph_tool import (
    GRAPH_TOOL_NAME,
    make_freehand_graph_tool_handler,
    ontology_graph_tool_spec,
)
from workbench.qa_engine.llm_config import (
    RuntimeLlmConfig,
    _make_online_config,
    discover_available_providers,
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
    """Use minimal thinking for fast Builder loops (`disabled` for DeepSeek/GLM-5.3, `reasoning_effort=low` for always-thinking `glm-5.4`)."""
    low = (model_name or "").strip().lower()
    if "glm-5.4" in low:
        return {"reasoning_effort": "low"}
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
    if primary.mode != "auto" or _truthy_env("ONTOLOGY_EVAL_DISABLE_FALLBACK"):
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

    # Fallback probe across active provider registry DeepSeek Flash channels
    src_name, _dp, _dm, provs, candidates = discover_available_providers()
    cand_tuple = tuple(candidates)
    for pid, mid in (
        ("bohrium-dp", "dp-deepseek-v4.1-flash"),
        ("gpugeek", "DeepSeek-V4.1-Flash"),
        ("gpugeek", "DeepSeek-V4.1-Flash-1017"),
        ("bohrium-dp", "dp-deepseek-v4-pro"),
    ):
        prov = provs.get(pid)
        if not prov:
            continue
        cand_extra = build_extraction_request_extra(mid)
        if _probe(str(prov["base_url"]), str(prov["api_key"]), mid, cand_extra):
            cfg = _make_online_config(
                mode="auto_fallback",
                source=f"{src_name}:{pid}",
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
- 只读 `ontology_graph`：优先查询当前「{domain_name}」基线 `{baseline_version}`；范围由运行时锁定，禁止改查其他领域或版本，不得用它修改草稿或已发布数据。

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
- 只读 `ontology_graph`：查询当前「{domain_name}」空基线 `{baseline_version}`；四组词项为空数组是正常结果，禁止改查其他领域或已发布版本，不得用它修改草稿或已发布数据。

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
    baseline_bundle: OntologyBundle,
    allowed_scopes: list[dict[str, str]],
    corpus_dir: Path,
    bridge_port: int,
    bridge_token: str,
    bridge_socket_path: Path | None = None,
    runtime_llm: RuntimeLlmConfig,
    request_extra: dict[str, Any],
    max_turns: int = 38,
    max_cost_usd: float | None = None,
    bash_timeout_s: int = 60,
    extra_deny_paths: list[Path] | None = None,
    provider_override: Any | None = None,
    draft_readonly: bool = False,
    host_vault_dir: Path | None = None,
    domain_manifest: LiteratureAlignmentManifest | None = None,
    topic_prompt: str = "",
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
    enable_native_draft_tools: bool = False,
) -> fh_agent.Agent:
    """Create a Builder Agent with controlled bash and baseline-scoped read-only graph queries."""
    session_dir.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)
    prompt_sha = assert_freehand_prompt_untouched()
    shutil.copyfile(FREEHAND_PROMPT_MD_PATH, session_dir / "prompt.md")
    if hashlib.sha256((session_dir / "prompt.md").read_bytes()).hexdigest() != prompt_sha:
        raise RuntimeError("Copied session prompt.md SHA-256 mismatch!")
    mount_readonly_skills_into_workspace(session_dir)

    cfg = {
        "model": runtime_llm.model or "stub-deterministic",
        "api_base": runtime_llm.base_url or "",
        "provider": fh_providers.CHAT,
        "api_key_env": "ONTOLOGY_LLM_API_KEY",
        "auth": "api_key" if runtime_llm.online else "none",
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
        "retry_budget_s": 25.0,
        "request_max_retries": 2,
        "stream_max_retries": 2,
        "unbounded_connection_retries": False,
    }
    (session_dir / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    agent = fh_agent.Agent(root=session_dir)
    agent.trace = fh_trace.Trace(trace_dir)
    agent.log_to_stderr = False
    agent.start()
    agent.extra_tools = [ontology_graph_tool_spec()]
    agent.tool_handlers[GRAPH_TOOL_NAME] = make_freehand_graph_tool_handler(
        agent=agent,
        data_dir=data_dir,
        allowed_scopes=allowed_scopes,
        baseline_bundle=baseline_bundle,
    )
    if enable_native_draft_tools:
        agent.extra_tools.extend([draft_edit_tool_spec(), validate_draft_tool_spec()])
        agent.tool_handlers[DRAFT_EDIT_TOOL_NAME] = make_freehand_draft_edit_handler(
            agent=agent,
            session_dir=session_dir,
            readonly_guarded=draft_readonly,
        )
        agent.tool_handlers[VALIDATE_DRAFT_TOOL_NAME] = make_freehand_validate_draft_handler(
            agent=agent,
            session_dir=session_dir,
            host_vault_dir=host_vault_dir or session_dir,
            baseline_bundle=baseline_bundle,
            domain_manifest=domain_manifest,
            topic_prompt=topic_prompt,
            target_module_id=target_module_id,
            target_module_ids=target_module_ids,
        )
    agent.bash_argv_wrapper = make_extraction_freehand_bash_wrapper(
        repo_root=repo_root,
        session_dir=session_dir,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
        bridge_socket_path=bridge_socket_path,
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        trace_dir=agent.trace.dir,
        extra_deny_paths=extra_deny_paths,
        draft_readonly=draft_readonly,
    )
    if runtime_llm.online and runtime_llm.api_key:
        secret_key = runtime_llm.api_key
        agent.credentials = lambda force_refresh=False: (secret_key, "api_key")  # type: ignore[method-assign]
    else:
        agent.credentials = lambda force_refresh=False: (None, "none")  # type: ignore[method-assign]
    if provider_override is not None:
        agent.provider = provider_override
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
        '<article-id pub-id-type="other">OFFLINE-STUB-2026</article-id>'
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
                doi=None,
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
