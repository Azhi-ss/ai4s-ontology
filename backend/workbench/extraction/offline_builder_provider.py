"""Deterministic scripted FreeHand `Chat` provider for `stub_mode` / `ONTOLOGY_LLM_OFFLINE=1` Builder sessions.

Executes real Seatbelt `bash` calls (`extraction_cli.py search`, `fetch --selected`, `validate`)
inside the single continuous FreeHand loop so unit & E2E tests exercise the exact same harness,
slash commands, read-only discussion rule, and SHA-256 file-hash state synchronization.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Literal

from workbench.extraction.builder_commands import BuilderSlashCommand, file_sha256_no_symlink
from workbench.extraction.job_prompts_and_stub import (
    _build_stub_draft_payload,
    _extract_clean_verbatim_quotes_from_workspace,
)
from workbench.extraction.module_boundary import adapt_stub_draft_for_target_module
from workbench.extraction.path_safety import (
    read_parsed_paper_markdown_bytes,
    resolve_contained_no_symlink,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
    write_parsed_paper_markdown,
)
from workbench.extraction.session_refinement_helpers import _apply_stub_refinement_to_draft
from workbench.extraction.session_target_and_vault import _CN_EN_TOPIC_HINTS
from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.freehand_runtime import providers as fh_providers


def _is_direct_auto_build_utterance(text: str, *, has_uploaded_materials: bool) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return False
    direct_phrases = (
        "直接抽",
        "全自动",
        "自己挑论文",
        "你自己挑",
        "一步跑完",
        "不用等我确认",
        "无需确认",
        "跳过选文",
        "直接跑完初稿",
        "直接出初稿",
        "直接建本体",
        "直接生成草稿",
    )
    if any(p in t for p in direct_phrases):
        return True
    if has_uploaded_materials:
        upload_direct = (
            "按上传",
            "基于上传",
            "根据上传",
            "抽这篇",
            "从这篇",
            "根据这篇",
            "用这篇",
            "抽完给我看",
            "开始建本体",
            "开始抽取",
        )
        if any(p in t for p in upload_direct):
            return True
    return False


def _is_explicit_confirmation(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return False
    if "?" in t or "？" in t:
        return False
    confirm_phrases = (
        "按你刚说的改",
        "按刚说的改",
        "按刚才说的改",
        "按这个改",
        "按此修改",
        "确认修改",
        "同意修改",
        "确认选文",
        "确认开抽",
        "开始建本体",
        "改吧",
        "就这么改",
        "好，按",
        "好的，按",
    )
    if any(p in t for p in confirm_phrases):
        return True
    cleaned = re.sub(r"[，。！？!.,\s]+", "", t)
    return cleaned in {"好", "好的", "确认", "可以", "行", "没问题", "同意", "ok", "yes"}


def _pick_english_search_query(user_text: str, domain_name: str) -> str:
    stripped = re.sub(r"^/(?:search|build|refine)\s*", "", (user_text or "").strip(), flags=re.IGNORECASE)
    ascii_phrases = re.findall(
        r"[A-Za-z][A-Za-z0-9\-/+]{2,}(?:\s+[A-Za-z][A-Za-z0-9\-/+]{2,})*",
        stripped,
    )
    if ascii_phrases:
        return " ".join(ascii_phrases[:4]).strip()
    for cn_kw, en_q, _slug in _CN_EN_TOPIC_HINTS:
        if cn_kw in stripped:
            return en_q
    for cn_kw, en_q, _slug in _CN_EN_TOPIC_HINTS:
        if cn_kw in domain_name:
            return en_q
    return f"{domain_name or 'materials'} processing microstructure characterization"


class ScriptedOfflineBuilderProvider(fh_providers.Chat):
    """Two-step scripted provider driving real Seatbelt `bash` inside FreeHand `Agent.submit()`."""

    def __init__(
        self,
        *,
        session_dir: Path,
        host_vault_dir: Path,
        session_id: str,
        mode: str,
        domain_name: str,
        baseline_bundle: OntologyBundle,
        user_text: str,
        slash_cmd: BuilderSlashCommand | None,
        has_uploaded_materials: bool,
        was_awaiting_selection: bool,
        target_module_id: str = "",
        target_module_ids: list[str] | None = None,
    ) -> None:
        self.session_dir = session_dir
        self.host_vault_dir = host_vault_dir
        self.session_id = session_id
        self.mode = mode
        self.domain_name = domain_name
        self.baseline_bundle = baseline_bundle
        self.user_text = user_text
        self.slash_cmd = slash_cmd
        self.has_uploaded_materials = has_uploaded_materials
        self.was_awaiting_selection = was_awaiting_selection
        self.target_module_id = target_module_id
        self.target_module_ids = list(target_module_ids or ([] if not target_module_id else [target_module_id]))
        self._step = 0
        self._summary_reply = ""

    def _decide_intent(self) -> Literal["search", "build", "refine", "discuss"]:
        has_draft = file_sha256_no_symlink(self.session_dir, "draft.json") is not None
        if self.slash_cmd == "search":
            return "search"
        if self.slash_cmd == "build":
            return "build"
        if self.slash_cmd == "refine":
            return "refine" if has_draft else "build"

        if has_draft:
            if _is_explicit_confirmation(self.user_text):
                return "refine"
            return "discuss"

        if self.was_awaiting_selection and _is_explicit_confirmation(self.user_text):
            return "build"
        if _is_direct_auto_build_utterance(
            self.user_text, has_uploaded_materials=self.has_uploaded_materials
        ):
            return "build"
        return "search"

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        body = self.body(agent)
        agent.sending(body, "messages")
        self._step += 1
        intent = self._decide_intent()

        if self._step == 1:
            cmd, desc = self._prepare_step1_command(intent)
            tool_call = {
                "id": f"stub_call_{agent.meta.get('turn', 0)}_{self._step}",
                "type": "function",
                "function": {
                    "name": "bash",
                    "arguments": json.dumps(
                        {"command": cmd, "description": desc},
                        ensure_ascii=False,
                    ),
                },
            }
            return {
                "output": {"role": "assistant", "content": "", "tool_calls": [tool_call]},
                "usage": {
                    "input_tokens": 900,
                    "input_tokens_details": {
                        "cached_tokens": 650 if int(agent.meta.get("turn") or 0) > 1 else 300,
                        "cache_write_tokens": 0,
                    },
                    "output_tokens": 140,
                    "output_tokens_details": {"reasoning_tokens": 0},
                },
                "model": "stub-deterministic",
                "status": "completed",
                "refusal": None,
                "incomplete_details": None,
            }

        reply_text = self._summary_reply or "已完成本轮工作区操作。"
        agent._on_stream("response.output_text.delta", {"delta": reply_text})
        agent._on_stream("response.output_item.done", {})
        agent._on_stream("response.completed", {})
        return {
            "output": {"role": "assistant", "content": reply_text},
            "usage": {
                "input_tokens": 1100,
                "input_tokens_details": {"cached_tokens": 850, "cache_write_tokens": 0},
                "output_tokens": 220,
                "output_tokens_details": {"reasoning_tokens": 0},
            },
            "model": "stub-deterministic",
            "status": "completed",
            "refusal": None,
            "incomplete_details": None,
        }

    def _prepare_step1_command(
        self, intent: Literal["search", "build", "refine", "discuss"]
    ) -> tuple[str, str]:
        q_en = _pick_english_search_query(self.user_text, self.domain_name)
        safe_q = q_en.replace('"', "")
        pending_rel = ".state/pending_proposal.txt"

        if intent == "search":
            has_cands = file_sha256_no_symlink(self.session_dir, "candidates.json") is not None
            append_flag = " --append" if has_cands else ""
            self._summary_reply = (
                f"已按 `workbench-ops` 规范完成四源学术检索（`{safe_q}`）并更新 `candidates.json`。\n\n"
                f"- **建议建模范围**：围绕「{self.domain_name or '目标领域'}」提炼通用工序、结构表征与物理单位指标（排除具体试样批号与单次实验值）。\n"
                "- 请在下方候选文献卡片中核对勾选后点击 **「确认选文并开始建本体」**（或输入 `/build`）。"
            )
            return (
                f'head -n 5 skills/workbench-ops/SKILL.md >/dev/null && python3 extraction_cli.py search --query "{safe_q}"{append_flag}',
                "阅读 workbench-ops 技能并检索生成 candidates.json",
            )

        if intent == "discuss":
            safe_write_bytes_no_symlink(
                self.session_dir, pending_rel, self.user_text.strip().encode("utf-8")
            )
            self._summary_reply = (
                "已按只读探讨模式核查当前 `draft.json` 与 `papers/` 原文依据（**未修改 `draft.json`**）：\n\n"
                f"- 针对你提出的「{self.user_text.strip()[:60]}」，建议在保持现有合格父类与逐字引句闭合的前提下，按你的思路原位增补/收敛对应词项并同步核验 `validate`。\n"
                "- **按这个改吗？**（回复「好，按你刚说的改」或发送 `/refine <具体指令>` 后我将立即落刀修改草稿）"
            )
            return (
                "python3 extraction_cli.py ont summary >/dev/null && ls -1 draft.json papers/ >/dev/null",
                "只读核查当前草稿与原文段落（不修改 draft.json）",
            )

        has_manifest_paper = False
        mpath = self.host_vault_dir / "literature-manifest.json"
        if mpath.is_file():
            try:
                m_doc = json.loads(mpath.read_text(encoding="utf-8"))
                has_manifest_paper = any(
                    isinstance(e, dict) and e.get("inclusion_status") == "included" and e.get("readable", True)
                    for e in (m_doc.get("entries") or [])
                )
            except Exception:  # noqa: BLE001
                has_manifest_paper = False

        sid_used, quotes_used = _extract_clean_verbatim_quotes_from_workspace(
            self.host_vault_dir, count=3
        )
        md_bytes = read_parsed_paper_markdown_bytes(self.host_vault_dir, sid_used)
        if md_bytes is not None:
            write_parsed_paper_markdown((self.host_vault_dir, self.session_dir), sid_used, md_bytes)
        if mpath.is_file():
            safe_write_bytes_no_symlink(
                self.session_dir, "literature-manifest.json", mpath.read_bytes()
            )

        staged_payload_rel = ".state/staged_draft_payload.json"
        has_existing_draft = file_sha256_no_symlink(self.session_dir, "draft.json") is not None
        if intent == "refine" and has_existing_draft:
            existing_draft = json.loads(
                safe_read_bytes_no_symlink(self.session_dir, "draft.json").decode("utf-8")
            )
            effective_instr = self.user_text
            if _is_explicit_confirmation(self.user_text):
                try:
                    saved_prop = (
                        safe_read_bytes_no_symlink(self.session_dir, pending_rel)
                        .decode("utf-8")
                        .strip()
                    )
                    if saved_prop:
                        effective_instr = saved_prop
                    resolve_contained_no_symlink(
                        self.session_dir, pending_rel, must_exist=True
                    ).unlink(missing_ok=True)
                except FileNotFoundError:
                    pass
            has_meta = file_sha256_no_symlink(self.session_dir, ".state/meta.json") is not None
            turn_seq = max(1, int(has_meta) + len(existing_draft.get("evidence") or []))
            next_draft, note = _apply_stub_refinement_to_draft(
                draft_doc=existing_draft,
                user_instruction=effective_instr,
                baseline_bundle=self.baseline_bundle,
                source_id=sid_used,
                quotes=quotes_used,
                turn_seq=turn_seq,
            )
            safe_write_bytes_no_symlink(
                self.session_dir,
                staged_payload_rel,
                (json.dumps(next_draft, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            )
            self._summary_reply = note
            return (
                "cp .state/staged_draft_payload.json draft.json && python3 extraction_cli.py validate",
                "按已确认方案原位更新 draft.json 并运行快速确定性门禁 validate",
            )

        stub_draft = _build_stub_draft_payload(
            baseline_bundle=self.baseline_bundle,
            topic=self.user_text[:80],
            source_id=sid_used,
            quotes=quotes_used,
            suffix=self.session_id[-4:],
        )
        if self.target_module_ids or self.target_module_id:
            stub_draft = adapt_stub_draft_for_target_module(
                stub_draft,
                target_module_id=self.target_module_id,
                target_module_ids=self.target_module_ids,
                baseline_bundle=self.baseline_bundle,
                source_id=sid_used,
                quotes=quotes_used,
                suffix=self.session_id[-4:],
            )
        safe_write_bytes_no_symlink(
            self.session_dir,
            staged_payload_rel,
            (json.dumps(stub_draft, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        rules_cmd = ""
        if self.mode == "cold_start" and stub_draft.get("extraction_rules_addition"):
            safe_write_bytes_no_symlink(
                self.session_dir,
                ".state/staged_rules.txt",
                (str(stub_draft["extraction_rules_addition"]) + "\n").encode("utf-8"),
            )
            rules_cmd = " && cp .state/staged_rules.txt domain-rules.txt"

        fetch_prefix = ""
        has_cands_now = file_sha256_no_symlink(self.session_dir, "candidates.json") is not None
        if not has_manifest_paper and has_cands_now:
            fetch_prefix = "python3 extraction_cli.py fetch --selected >/dev/null && "
        elif not has_manifest_paper and not self.has_uploaded_materials:
            fetch_prefix = (
                f'python3 extraction_cli.py search --query "{safe_q}" >/dev/null && '
                "python3 extraction_cli.py fetch --selected >/dev/null && "
            )

        self._summary_reply = "已完成文献全文核对、初稿概念树与逐字引句构建，并通过 `extraction_cli.py validate` 零结构错误自检。"
        return (
            f"head -n 5 skills/workbench-ops/SKILL.md skills/domain-ontology-design/SKILL.md >/dev/null && "
            f"{fetch_prefix}cp .state/staged_draft_payload.json draft.json{rules_cmd} && python3 extraction_cli.py validate",
            "按需阅读技能、拉取选定全文、生成 draft.json 并通过 validate 校验",
        )
