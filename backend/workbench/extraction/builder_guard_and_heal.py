"""Programmatic dual-state readonly guard and single-shot deterministic gate self-heal for Builder turns."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

from workbench.extraction.builder_commands import (
    BuilderSlashCommand,
    compute_draft_state_sha256,
    file_sha256_no_symlink,
)
from workbench.extraction.path_safety import (
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
)
from workbench.extraction.review_bridge import evaluate_and_review_draft
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
from workbench.qa_engine.llm_config import RuntimeLlmConfig

PENDING_PROPOSAL_REL = ".state/pending_proposal.json"

_PROPOSAL_ASK_RE = re.compile(
    r"(按这个(?:方案)?(?:直接)?(?:修改|改|执行)|按以上.{0,12}(?:改动|方案)?(?:执行|改)吗|"
    r"拟(?:修改|执行|调整|增补)方案|修改方案如下|请问.{0,16}(?:修改|改|执行|增补)吗|"
    r"确认.{0,12}(?:执行|修改|改)吗|是否需要按(?:建议|此方案)(?:调整|修改|增补))",
    re.S,
)

_USER_CONFIRM_RE = re.compile(
    r"(?:^|[\s，,。！!])(?:好|好的|行|可以|确认|同意|就按|按你刚才|按刚说的|按这个|按方案|按上面|改吧|执行吧|直接改|就这样改)",
    re.I,
)

_USER_EXPLORATORY_Q_RE = re.compile(
    r"(你怎么看|怎么样[？?]?$|要不要|帮我检查|帮我核对|先别动|先列方案|别直接改|有没有问题|漏掉了哪些|感觉需要修改|可能更顺口)",
    re.I,
)

_USER_REJECT_RE = re.compile(
    r"(不用改|先不用|算了|不要改|先不改|取消|别改|不改了|暂不|先不动|否决|不需要改)",
    re.I,
)


def assistant_text_has_pending_proposal(text: str) -> bool:
    """Return True if an assistant discussion reply presented an actionable edit proposal awaiting confirmation."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return bool(_PROPOSAL_ASK_RE.search(cleaned))


def user_text_confirms_proposal(user_text: str) -> bool:
    """Return True if user reply affirmatively confirms a previously presented assistant proposal."""
    cleaned = (user_text or "").strip()
    if not cleaned:
        return False
    if _USER_REJECT_RE.search(cleaned) or _USER_EXPLORATORY_Q_RE.search(cleaned):
        return False
    if cleaned.endswith(("?", "？")) and not _USER_CONFIRM_RE.search(cleaned):
        return False
    return bool(_USER_CONFIRM_RE.search(cleaned))


def has_pending_assistant_proposal(session: dict[str, Any], session_dir: Path) -> bool:
    """Detect whether the immediately preceding assistant turn left a pending edit proposal awaiting confirmation."""
    # 1. Check lightweight workspace marker
    try:
        raw = safe_read_bytes_no_symlink(session_dir, PENDING_PROPOSAL_REL)
        marker = json.loads(raw.decode("utf-8"))
        if isinstance(marker, dict) and marker.get("pending") is True:
            return True
    except Exception:  # noqa: BLE001
        pass

    # 2. Check the latest assistant message persisted in SQLite session history
    msgs = session.get("messages") or []
    for msg in reversed(msgs):
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "assistant":
            if msg.get("turn_kind") in ("draft_build", "draft_refine"):
                return False
            return assistant_text_has_pending_proposal(str(msg.get("content") or ""))
    return False


def update_pending_proposal_marker(session_dir: Path, *, pending: bool) -> None:
    """Persist or clear `.state/pending_proposal.json` after each turn."""
    payload = json.dumps({"pending": bool(pending)}, ensure_ascii=False) + "\n"
    try:
        safe_write_bytes_no_symlink(session_dir, PENDING_PROPOSAL_REL, payload.encode("utf-8"))
    except Exception:  # noqa: BLE001
        pass


def should_enforce_readonly_draft_guard(
    *,
    session: dict[str, Any],
    session_dir: Path,
    effective_cmd: BuilderSlashCommand | None,
    user_text: str,
    pre_draft_sha: str | None,
) -> bool:
    """Decide whether `draft.json` must be physically write-locked during this turn.

    - Explicit `/build` or `/refine`: NEVER locked (False).
    - Explicit `/search`: ALWAYS locked if draft exists (True).
    - No existing `draft.json`: NOT locked (False).
    - Existing `draft.json` + plain chat (`effective_cmd is None`):
      * Unlocked (False) ONLY when a prior assistant message left a pending edit proposal
        AND the user's current turn affirmatively confirms executing it;
      * Locked (True) otherwise — physically preventing unauthorized edits on first-turn
        questions, critiques, or vague modification ideas.
    """
    if effective_cmd in ("build", "refine"):
        return False
    if pre_draft_sha is None:
        return False
    if effective_cmd == "search":
        return True
    if has_pending_assistant_proposal(session, session_dir) and user_text_confirms_proposal(user_text):
        return False
    return True


class ReadonlyDraftLock:
    """Context manager combining `chmod 0444` physical lock with pre-turn snapshot rollback."""

    def __init__(self, session_dir: Path, *, active: bool) -> None:
        self.session_dir = session_dir
        self.active = active
        self.draft_path = session_dir / "draft.json"
        self.rules_path = session_dir / "domain-rules.txt"
        self._pre_draft_bytes: bytes | None = None
        self._pre_rules_bytes: bytes | None = None
        self._orig_mode: int | None = None
        self.intercepted_mutation: bool = False

    def __enter__(self) -> ReadonlyDraftLock:
        if not self.active:
            return self
        if self.draft_path.is_file() and not self.draft_path.is_symlink():
            self._pre_draft_bytes = self.draft_path.read_bytes()
            try:
                self._orig_mode = self.draft_path.stat().st_mode & 0o777
                os.chmod(self.draft_path, 0o444)
            except OSError:
                self._orig_mode = None
        if self.rules_path.is_file() and not self.rules_path.is_symlink():
            self._pre_rules_bytes = self.rules_path.read_bytes()
        return self

    def enforce_and_restore(self) -> bool:
        """Restore write permission and roll back any unauthorized mutation; returns True if mutation was blocked."""
        if not self.active:
            return False
        if self.draft_path.exists() and not self.draft_path.is_symlink():
            try:
                os.chmod(self.draft_path, self._orig_mode or 0o644)
            except OSError:
                pass
        mutated = False
        if self._pre_draft_bytes is not None:
            cur = self.draft_path.read_bytes() if self.draft_path.is_file() else None
            if cur != self._pre_draft_bytes:
                self.draft_path.write_bytes(self._pre_draft_bytes)
                mutated = True
        if self._pre_rules_bytes is not None:
            cur_r = self.rules_path.read_bytes() if self.rules_path.is_file() else None
            if cur_r != self._pre_rules_bytes:
                self.rules_path.write_bytes(self._pre_rules_bytes)
                mutated = True
        self.intercepted_mutation = mutated
        return mutated

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.enforce_and_restore()


def run_single_deterministic_self_heal_if_needed(
    *,
    agent: Any,
    session_dir: Path,
    host_vault_dir: Path,
    baseline_bundle: OntologyBundle,
    domain_manifest: LiteratureAlignmentManifest | None,
    topic_summary: str,
    target_module_id: str,
    target_module_ids: list[str] | None = None,
    synced_draft_sha: str | None,
    readonly_guarded: bool,
    fh_status: str,
    final_reply: str,
    is_cancelled: Callable[[], bool],
    set_stage: Callable[[str, str | None], None],
    max_heal_turns: int = 6,
    deadline_monotonic: float | None = None,
) -> tuple[str, str, bool]:
    """If an authorized edit changed `draft.json` and failed fast deterministic gate, perform at most 1 bounded hot-cache self-heal."""
    if readonly_guarded or is_cancelled():
        return fh_status, final_reply, False
    if fh_status not in ("replied", "done"):
        return fh_status, final_reply, False
    if deadline_monotonic is not None and (deadline_monotonic - time.monotonic()) < 20.0:
        return fh_status, final_reply, False

    post_draft_sha = file_sha256_no_symlink(session_dir, "draft.json")
    post_state_sha = compute_draft_state_sha256(session_dir)
    draft_changed = (
        post_draft_sha is not None
        and post_state_sha is not None
        and post_state_sha != synced_draft_sha
    )
    if not draft_changed:
        return fh_status, final_reply, False

    offline_gate_llm = RuntimeLlmConfig(online=False, mode="offline", source="fast_gate_precheck")
    eval_res = evaluate_and_review_draft(
        workspace_dir=session_dir,
        vault_dir=host_vault_dir,
        domain_manifest=domain_manifest,
        draft_rel_path="draft.json",
        baseline_bundle=baseline_bundle,
        topic_prompt=topic_summary,
        runtime_llm=offline_gate_llm,
        run_llm_review=False,
        allow_auto_downgrade=True,
        include_offline_auto_review=False,
        target_module_id=target_module_id,
        target_module_ids=target_module_ids,
    )
    if eval_res.get("overall_approved"):
        return fh_status, final_reply, False

    if is_cancelled():
        return "cancelled", "", False

    det = eval_res.get("deterministic_gate") or {}
    errs = det.get("errors") or [eval_res.get("error") or "deterministic gate failed"]
    err_lines = "\n".join(f"- {str(e)[:260]}" for e in errs[:12])
    set_stage(
        "validating_draft",
        f"检测到草稿尚有 {len(errs)} 项确定性门禁错误，触发轮末单次热缓存自愈修复…",
    )
    note = (
        "[harness] 轮末确定性门禁（build_bundle.py + G01–G10 + G12 模块边界 + G13 T-Box 稳定性）检测到以下待修复错误，请一次性原地修完并重跑校验：\n"
        f"{err_lines}"
    )
    agent.append_note(note)
    heal_prompt = (
        "请针对上述确定性门禁报错精准修复当前 `draft.json`（优先使用 `python3 extraction_cli.py draft patch|remove|upsert` 局部修改，保留无关合法词项与定义），"
        "修复后务必通过 `python3 extraction_cli.py validate` 并简明汇报结果。"
    )
    agent_cfg = getattr(agent, "cfg", None)
    prev_max_turns = agent_cfg.get("max_turns") if isinstance(agent_cfg, dict) else None
    if isinstance(agent_cfg, dict):
        capped = min(int(prev_max_turns or max_heal_turns), max(1, int(max_heal_turns)))
        agent_cfg["max_turns"] = capped
    try:
        healed_status, healed_reply = agent.submit(heal_prompt, clear_cancel=False)
    except Exception as exc:  # noqa: BLE001
        if exc.__class__.__name__ == "Cancelled" or is_cancelled():
            return "cancelled", "", True
        raise
    finally:
        if isinstance(agent_cfg, dict) and prev_max_turns is not None:
            agent_cfg["max_turns"] = prev_max_turns
    return healed_status, healed_reply, True


__all__ = [
    "PENDING_PROPOSAL_REL",
    "ReadonlyDraftLock",
    "assistant_text_has_pending_proposal",
    "has_pending_assistant_proposal",
    "run_single_deterministic_self_heal_if_needed",
    "should_enforce_readonly_draft_guard",
    "update_pending_proposal_marker",
    "user_text_confirms_proposal",
]
