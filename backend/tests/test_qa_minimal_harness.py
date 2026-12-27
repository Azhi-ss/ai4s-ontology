"""Offline unit tests for QA minimal-engineering harness (v1 qa_cite/self-heal/retry + v2 native tools)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from workbench.qa_engine.freehand_adapter import (
    build_freehand_config,
    prepare_freehand_agent,
    stream_freehand_agent_chat,
)
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.qa_cite_cli import QA_CITE_CLI_FILENAME, write_qa_cite_cli
from workbench.qa_engine.qa_contract_guard import (
    RetryingProviderProxy,
    build_harness_prompt_addendum,
    check_qa_turn_contract,
    resolve_qa_harness_variant,
    wrap_provider_with_retry,
)
from workbench.qa_engine.qa_native_tools import build_v2_native_tools, normalize_sci_text
from workbench.qa_engine.sandbox import detect_sandbox_status, make_freehand_bash_wrapper

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_mini_domain(tmp_path: Path) -> tuple[Path, list[dict[str, str]]]:
    data_dir = tmp_path / "data"
    (data_dir / ".workbench").mkdir(parents=True, exist_ok=True)
    dom = data_dir / "domains" / "steel"
    parsed = dom / "parsed"
    parsed.mkdir(parents=True)
    (parsed / "STEEL_INC1.md").write_text(
        "## Page 2\n\n"
        "[¶1] After holding at 400 ◦ C for 10 h, residual delta-ferrite decreased to 22%, "
        "and after 900 ◦ C for 10 h it reduced to 11%. Annealing window was 1050–1200 ◦ C.\n\n"
        "[¶2] Particle diameter changed from 19 µm to 60 nm during milling.\n",
        encoding="utf-8",
    )
    (parsed / "STEEL_EXCL1.md").write_text(
        "# [Page 1]\n\n[¶1] SECRET_EXCLUDED_TOKEN_999 experimental alloy.\n",
        encoding="utf-8",
    )
    manifest = {
        "schema_version": "1.0.0",
        "domain_id": "steel",
        "baseline_version": "1.0.0",
        "generated_at": "2026-12-26T00:00:00Z",
        "entries": [
            {
                "source_id": "STEEL_INC1",
                "code_number": "STEEL-001",
                "title": "304L Residual Ferrite Study",
                "sha256": "a" * 64,
                "kind": "research_article",
                "reading_status": "read_with_evidence",
                "inclusion_status": "included",
                "parsed_rel_path": "domains/steel/parsed/STEEL_INC1.md",
                "corpus_rel_path": "steel/inc1.pdf",
            },
            {
                "source_id": "STEEL_EXCL1",
                "code_number": "STEEL-002",
                "title": "Pending Review Paper",
                "sha256": "b" * 64,
                "kind": "research_article",
                "reading_status": "not_read",
                "inclusion_status": "excluded_pending_review",
                "exclusion_reason": "pending_review",
                "parsed_rel_path": None,
                "corpus_rel_path": "steel/excl1.pdf",
            },
        ],
    }
    (dom / "literature-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Also create a second domain to test cross-domain isolation
    other = data_dir / "domains" / "alu" / "parsed"
    other.mkdir(parents=True)
    (other / "ALU_OTHER.md").write_text("# [Page 1]\n\n[¶1] AA6061 alloy.\n", encoding="utf-8")
    (data_dir / "domains" / "alu" / "literature-manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "domain_id": "alu",
                "baseline_version": "1.0.0",
                "generated_at": "2026-12-26T00:00:00Z",
                "entries": [
                    {
                        "source_id": "ALU_OTHER",
                        "code_number": "ALU-001",
                        "title": "Alu Paper",
                        "sha256": "c" * 64,
                        "kind": "research_article",
                        "reading_status": "read_with_evidence",
                        "inclusion_status": "included",
                        "parsed_rel_path": "domains/alu/parsed/ALU_OTHER.md",
                        "corpus_rel_path": "alu/other.pdf",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    scopes = [
        {
            "domain_id": "steel",
            "display_name": "钢铁",
            "version": "1.0.0",
            "module_id": "M2",
        }
    ]
    return data_dir, scopes


def _online_dummy_llm() -> RuntimeLlmConfig:
    return RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="unit_test",
        provider_id="test",
        base_url="https://example.invalid/v1",
        model="test-model",
        api_key="dummy-test-key-not-real",
        context_window=128000,
    )


def test_qa_cite_cli_atomic_and_sandbox_cwd_safe(tmp_path: Path) -> None:
    data_dir, scopes = _make_mini_domain(tmp_path)
    sdir = tmp_path / "session"
    sdir.mkdir()
    (sdir / ".tmp").mkdir()
    cli_path = write_qa_cite_cli(sdir)
    assert cli_path.name == QA_CITE_CLI_FILENAME and cli_path.is_file()
    # Multi-turn idempotency: second call on 0o555 read-only file must not raise PermissionError
    assert write_qa_cite_cli(sdir) == cli_path

    status = detect_sandbox_status()
    if not status.available:
        pytest.skip("OS sandbox unavailable")

    wrap = make_freehand_bash_wrapper(
        data_dir=data_dir,
        repo_root=REPO_ROOT,
        session_dir=sdir,
        allowed_scopes=scopes,
    )
    cmd = (
        'cd "$ONTOLOGY_DATA_DIR/domains/steel/parsed" && '
        'python3 "$FREEHAND_SESSION/qa_cite.py" add --ref 1 --domain steel --source STEEL_INC1 '
        '--location "物理第2页 ¶1" --quote "residual delta-ferrite decreased to 22%" --summary "22%" && '
        'python3 "$FREEHAND_SESSION/qa_cite.py" add --ref 2 --domain steel --source STEEL_INC1 '
        '--location "物理第2页 ¶1" --quote "NON_EXISTENT_QUOTE_XYZ" --summary "miss" && '
        'python3 "$FREEHAND_SESSION/qa_cite.py" add --ref 3 --domain steel --source STEEL_EXCL1 '
        '--location "物理第1页 ¶1" --quote "SECRET_EXCLUDED_TOKEN_999" --summary "excl"'
    )
    argv, cwd, env = wrap(["/bin/bash", "-lc", cmd], str(sdir), {})
    proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    assert "VERIFIED (verbatim_quote)" in proc.stdout
    assert "WARN (downgraded=" in proc.stdout
    assert "REJECTED (STEEL_EXCL1)" in proc.stdout
    saved = json.loads((sdir / "citations.json").read_text(encoding="utf-8"))
    assert [c["ref"] for c in saved] == [1, 2, 3]

    # Clear works from read-only cwd too
    argv2, cwd2, env2 = wrap(
        ["/bin/bash", "-lc", 'cd "$ONTOLOGY_DATA_DIR" && python3 "$FREEHAND_SESSION/qa_cite.py" clear'],
        str(sdir),
        {},
    )
    proc2 = subprocess.run(argv2, cwd=cwd2, env=env2, capture_output=True, text=True, timeout=20)
    assert proc2.returncode == 0
    assert json.loads((sdir / "citations.json").read_text(encoding="utf-8")) == []


def test_contract_guard_checks_all_objective_violations(tmp_path: Path) -> None:
    data_dir, scopes = _make_mini_domain(tmp_path)
    sdir = tmp_path / "sess"
    sdir.mkdir()
    (sdir / "citations.json").write_text("[]", encoding="utf-8")

    # 1. Clean positive pass
    ok_issues = check_qa_turn_contract(
        answer_text="> **核心论断**：400 °C 保温 10 h 后残余铁素体降至 22% [1]。",
        citations=[{"ref": 1, "source_type": "library", "source_id": "STEEL_INC1", "quote_kind": "verbatim_quote"}],
        scopes=scopes,
        data_dir=data_dir,
        session_dir=sdir,
    )
    assert ok_issues == []

    # 2. Dangling ref + broken qa-chart + internal leak + self redirect
    bad_answer = (
        "见引用 [1] 和 [2]，已写入 citations.json。\n"
        "```qa-chart\n{bad json\n```\n"
        "```qa-module-redirect\n"
        '{"domain_id":"steel","target_module_id":"M2","target_status":"mounted"}\n'
        "```"
    )
    issues = check_qa_turn_contract(
        answer_text=bad_answer,
        citations=[{"ref": 1, "source_type": "library", "source_id": "STEEL_INC1", "quote_kind": "source_summary"}],
        scopes=scopes,
        data_dir=data_dir,
        session_dir=sdir,
    )
    joined = "\n".join(issues)
    assert "dangling_refs=[2]" in joined
    assert "broken_qa-chart_json" in joined
    assert "same_domain_redirect_forbidden" in joined
    assert "mixed_redirect_and_citations" in joined
    assert "internal_leak" in joined
    assert "non_verbatim_quotes(refs=[1])" in joined

    # 3. Spurious citations on refusal lead
    refusal_bad = check_qa_turn_contract(
        answer_text="> **核心论断**：当前所选领域的入库文献未涉及该牌号成分数据 [1]。",
        citations=[{"ref": 1, "source_type": "library", "source_id": "STEEL_INC1", "quote_kind": "verbatim_quote"}],
        scopes=scopes,
        data_dir=data_dir,
        session_dir=sdir,
    )
    assert any("spurious_citations_on_refusal" in x for x in refusal_bad)


def test_v2_native_tools_unicode_search_isolation_and_submit(tmp_path: Path) -> None:
    data_dir, scopes = _make_mini_domain(tmp_path)
    sdir = tmp_path / "sess"
    sdir.mkdir()
    (sdir / "CATALOG.md").write_text("# 馆藏目录\n- STEEL_INC1\n", encoding="utf-8")

    assert normalize_sci_text("400 ◦ C and 19 µm — 1050–1200℃") == "400 °c and 19 um - 1050-1200°c"

    specs, handlers = build_v2_native_tools(
        data_dir=data_dir,
        session_dir=sdir,
        allowed_scopes=scopes,
        web_search_enabled=False,
    )
    assert [s["name"] for s in specs] == ["library_read", "submit_citations"]

    # catalog
    cat = handlers["library_read"]({"action": "catalog"}, 1)
    assert "STEEL_INC1" in cat

    # Unicode-normalized search matches 400 ◦ C and 19 µm
    s_res = handlers["library_read"]({"action": "search", "query": "400 °C 22% 19 um"}, 2)
    assert "STEEL_INC1" in s_res and "400 ◦ C" in s_res
    assert "SECRET_EXCLUDED_TOKEN_999" not in s_res

    # Excluded paper denied
    excl_res = handlers["library_read"]({"action": "read", "source_id": "STEEL_EXCL1"}, 3)
    assert "ACCESS_DENIED" in excl_res

    # Cross-domain denied
    cross_res = handlers["library_read"]({"action": "search", "domain_id": "alu", "query": "AA6061"}, 4)
    assert "ACCESS_DENIED" in cross_res

    # Read page & block window
    read_res = handlers["library_read"]({"action": "read", "source_id": "STEEL_INC1", "page": 2}, 5)
    assert "1050–1200" in read_res

    # submit_citations verifies verbatim & rejects excluded
    sub_res = handlers["submit_citations"](
        {
            "citations": [
                {
                    "ref": 1,
                    "source_type": "library",
                    "source_id": "STEEL_INC1",
                    "location": "物理第2页 ¶1",
                    "quote": "residual delta-ferrite decreased to 22%",
                    "summary": "400°C 保温 10h 降至 22%",
                },
                {
                    "ref": 2,
                    "source_type": "library",
                    "source_id": "STEEL_EXCL1",
                    "location": "物理第1页 ¶1",
                    "quote": "SECRET_EXCLUDED_TOKEN_999",
                    "summary": "excluded",
                },
            ]
        },
        6,
    )
    assert "VERIFIED (verbatim_quote)" in sub_res
    assert "REJECTED (STEEL_EXCL1)" in sub_res

    # Clear citations
    clr = handlers["submit_citations"]({"citations": []}, 7)
    assert "已清空" in clr
    assert json.loads((sdir / "citations.json").read_text(encoding="utf-8")) == []


def test_retrying_provider_proxy_retries_429_and_not_400(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("workbench.qa_engine.qa_contract_guard.time.sleep", lambda _s: None)

    class _FlakyProvider:
        def __init__(self, statuses: list[int]) -> None:
            self.statuses = list(statuses)
            self.calls = 0

        def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
            self.calls += 1
            if self.statuses:
                st = self.statuses.pop(0)
                raise fh_providers.HTTPStatusError(st, f"err {st}")
            return {"output": {"role": "assistant", "content": "ok"}, "usage": {}, "status": "completed"}

    class _DummyAgent:
        meta: dict[str, Any] = {}

    p429 = _FlakyProvider([429, 503])
    proxy = wrap_provider_with_retry(p429, max_retries=4)
    assert isinstance(proxy, RetryingProviderProxy)
    ag = _DummyAgent()
    resp = proxy.send(ag, None, "turn")
    assert resp["status"] == "completed"
    assert p429.calls == 3
    assert ag.meta["throttle_waits"] == 2

    p400 = _FlakyProvider([400])
    proxy400 = wrap_provider_with_retry(p400, max_retries=4)
    with pytest.raises(fh_providers.HTTPStatusError) as exc_info:
        proxy400.send(_DummyAgent(), None, "turn")
    assert exc_info.value.status == 400
    assert p400.calls == 1


def test_stream_one_shot_self_heal_emits_reset_and_repairs_once(tmp_path: Path) -> None:
    status = detect_sandbox_status()
    if not status.available:
        pytest.skip("OS sandbox unavailable")

    data_dir, scopes = _make_mini_domain(tmp_path)

    class _SelfHealMockProvider(fh_providers.Chat):
        def __init__(self) -> None:
            self.calls = 0

        def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                # Draft violates contract: dangling [1] + mentions citations.json
                return {
                    "output": {
                        "role": "assistant",
                        "content": "400 °C 保温 10 h 降至 22% [1]，详见 citations.json。",
                    },
                    "usage": {"input_tokens": 100, "output_tokens": 30},
                    "model": "mock-model-v1",
                    "status": "completed",
                }
            if self.calls == 2:
                # Self-heal calls submit_citations
                return {
                    "output": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_heal_1",
                                "type": "function",
                                "function": {
                                    "name": "submit_citations",
                                    "arguments": json.dumps(
                                        {
                                            "citations": [
                                                {
                                                    "ref": 1,
                                                    "source_type": "library",
                                                    "domain_id": "steel",
                                                    "source_id": "STEEL_INC1",
                                                    "location": "物理第2页 ¶1",
                                                    "quote": "residual delta-ferrite decreased to 22%",
                                                    "summary": "400°C 保温 10h 降至 22%",
                                                }
                                            ]
                                        }
                                    ),
                                },
                            }
                        ],
                    },
                    "usage": {"input_tokens": 120, "output_tokens": 40},
                    "model": "mock-model-v1",
                    "status": "completed",
                }
            # Final repaired prose
            return {
                "output": {
                    "role": "assistant",
                    "content": "> **核心论断**：400 °C 保温 10 h 后残余铁素体降至 22% [1]。",
                },
                "usage": {"input_tokens": 140, "output_tokens": 25},
                "model": "mock-model-v1",
                "status": "completed",
            }

    prov = _SelfHealMockProvider()
    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=REPO_ROOT,
            scopes=scopes,
            messages=[{"role": "user", "content": "400°C保温10h残余铁素体是多少？"}],
            runtime_llm=_online_dummy_llm(),
            web_search_enabled=False,
            provider_override=prov,
            harness_variant="v2",
        )
    )
    parsed: list[tuple[str, dict[str, Any]]] = []
    cur = ""
    for f in frames:
        for line in f.splitlines():
            if line.startswith("event:"):
                cur = line[6:].strip()
            elif line.startswith("data:") and cur:
                parsed.append((cur, json.loads(line[5:].strip())))
                cur = ""

    assert any(k == "reset" for k, _ in parsed), "Expected SSE reset frame on self-heal"
    deltas: list[str] = []
    for k, p in parsed:
        if k == "reset":
            deltas.clear()
        elif k == "delta":
            deltas.append(str(p.get("text") or ""))
    final_text = "".join(deltas)
    assert "citations.json" not in final_text
    assert "22% [1]" in final_text

    cites = next(p["citations"] for k, p in parsed if k == "citations")
    assert len(cites) == 1 and cites[0]["quote_kind"] == "verbatim_quote"
    done = next(p for k, p in parsed if k == "done")
    assert done["eval_telemetry"]["self_heal_triggered"] is True
    assert done["eval_telemetry"]["harness_variant"] == "v2"
    assert prov.calls == 3


def test_variant_switching_and_web_compat(tmp_path: Path) -> None:
    data_dir, scopes = _make_mini_domain(tmp_path)
    llm = _online_dummy_llm()

    # baseline: zero extra_tools, no qa_cite.py, original retry_budget_s=15
    s_base = tmp_path / "s_base"
    cfg_base = build_freehand_config(
        data_dir=data_dir, repo_root=REPO_ROOT, session_dir=s_base, runtime_llm=llm,
        allowed_scopes=scopes, harness_variant="baseline",
    )
    assert cfg_base["retry_budget_s"] == 15.0
    ag_base = prepare_freehand_agent(
        data_dir=data_dir, repo_root=REPO_ROOT, session_dir=s_base, runtime_llm=llm,
        allowed_scopes=scopes, harness_variant="baseline",
    )
    assert ag_base.extra_tools == []
    assert not (s_base / QA_CITE_CLI_FILENAME).exists()
    assert build_harness_prompt_addendum("baseline", scopes=scopes, web_search_enabled=True) == ""

    # v1: qa_cite.py present, extra_tools empty, retry_budget_s=45
    s_v1 = tmp_path / "s_v1"
    ag_v1 = prepare_freehand_agent(
        data_dir=data_dir, repo_root=REPO_ROOT, session_dir=s_v1, runtime_llm=llm,
        allowed_scopes=scopes, harness_variant="v1",
    )
    assert ag_v1.extra_tools == []
    assert (s_v1 / QA_CITE_CLI_FILENAME).is_file()
    assert isinstance(ag_v1.provider, RetryingProviderProxy)

    # v2: both native tools mounted + web_search hint preserved
    s_v2 = tmp_path / "s_v2"
    ag_v2 = prepare_freehand_agent(
        data_dir=data_dir, repo_root=REPO_ROOT, session_dir=s_v2, runtime_llm=llm,
        allowed_scopes=scopes, harness_variant="v2", web_search_enabled=True,
    )
    assert [t["name"] for t in ag_v2.extra_tools] == ["library_read", "submit_citations"]
    assert "qa_search.py" in build_harness_prompt_addendum("v2", scopes=scopes, web_search_enabled=True)
    assert resolve_qa_harness_variant("invalid-xyz") == "v2"
    assert resolve_qa_harness_variant(None) == "v2"


def test_sandbox_denies_repo_agents_eval_truth(tmp_path: Path) -> None:
    from workbench.qa_engine.sandbox_linux import (
        build_bwrap_argv,
        build_docker_argv,
        build_strict_docker_argv,
    )

    data_dir, scopes = _make_mini_domain(tmp_path)
    sdir = tmp_path / "sess"
    sdir.mkdir()
    (sdir / ".tmp").mkdir()

    # 1. Real macOS Seatbelt / Linux bwrap kernel denial against <repo_root>/.agents/hillclimb/qa-grounded/cases.json
    status = detect_sandbox_status()
    cases_path = REPO_ROOT / ".agents" / "hillclimb" / "qa-grounded" / "cases.json"
    if status.available and status.backend in ("seatbelt", "bwrap") and cases_path.is_file():
        wrap = make_freehand_bash_wrapper(
            data_dir=data_dir,
            repo_root=REPO_ROOT,
            session_dir=sdir,
            allowed_scopes=scopes,
        )
        argv, cwd, env = wrap(
            ["/bin/bash", "-lc", f'cat "{cases_path}"'],
            str(sdir),
            {},
        )
        proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=15)
        assert proc.returncode != 0
        assert "qa_spf_01" not in proc.stdout
        if status.backend == "seatbelt":
            assert "Operation not permitted" in (proc.stderr + proc.stdout)

    # 2. Structural Linux bwrap & Docker argv masking of <repo_root>/.agents + intact network isolation
    fake_repo = tmp_path / "repo"
    (fake_repo / ".agents" / "hillclimb").mkdir(parents=True)
    (fake_repo / "backend").mkdir(parents=True)

    bwrap_cmd = build_bwrap_argv(
        ["/bin/bash", "-c", "ls"],
        data_real=data_dir.resolve(),
        repo_real=fake_repo.resolve(),
        sess_real=sdir.resolve(),
        allowed_scopes=scopes,
    )
    bwrap_joined = " ".join(bwrap_cmd)
    assert f"--perms 000 --tmpfs {fake_repo.resolve() / '.agents'}" in bwrap_joined

    docker_cmd = build_docker_argv(
        "ls",
        data_real=data_dir.resolve(),
        repo_real=fake_repo.resolve(),
        sess_real=sdir.resolve(),
        allowed_scopes=scopes,
    )
    assert "--network" in docker_cmd and "none" in docker_cmd
    assert "type=tmpfs,destination=/app/.agents,tmpfs-mode=000" in docker_cmd

    strict_docker = build_strict_docker_argv(
        ["/bin/bash", "-lc", "ls"],
        data_real=data_dir.resolve(),
        repo_real=fake_repo.resolve(),
        sess_real=sdir.resolve(),
        allowed_scopes=scopes,
    )
    assert "--network" in strict_docker and "none" in strict_docker
    assert "type=tmpfs,destination=/app/.agents,tmpfs-mode=000" in strict_docker


def test_deadline_monotonic_truncates_retry_and_aborts_self_heal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time as _time

    slept: list[float] = []
    monkeypatch.setattr("workbench.qa_engine.qa_contract_guard.time.sleep", lambda s: slept.append(s))

    class _Always429:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
            self.calls += 1
            exc = fh_providers.HTTPStatusError(429, "rate limited")
            exc.retry_after = 60.0  # type: ignore[attr-defined]
            raise exc

    class _DummyAgent:
        meta: dict[str, Any] = {}

    # 1. Expired deadline aborts immediately before any call
    p0 = _Always429()
    proxy0 = wrap_provider_with_retry(p0, max_retries=4, deadline_monotonic=_time.monotonic() - 1.0)
    with pytest.raises(TimeoutError):
        proxy0.send(_DummyAgent(), None, "turn")
    assert p0.calls == 0

    # 2. Tight deadline truncates 60s Retry-After sleep to <= remaining budget
    now_box = [100.0]
    monkeypatch.setattr("workbench.qa_engine.qa_contract_guard.time.monotonic", lambda: now_box[0])

    def _advancing_sleep(s: float) -> None:
        slept.append(s)
        now_box[0] += s + 0.6

    monkeypatch.setattr("workbench.qa_engine.qa_contract_guard.time.sleep", _advancing_sleep)
    p1 = _Always429()
    proxy1 = wrap_provider_with_retry(p1, max_retries=4, deadline_monotonic=102.0)
    with pytest.raises(TimeoutError):
        proxy1.send(_DummyAgent(), None, "turn")
    assert len(slept) == 1 and slept[0] <= 1.55
    assert p1.calls <= 2

    # 3. Exhausted deadline before self-heal aborts repair turn without calling model again
    real_monotonic = _time.monotonic
    clock_offset = [0.0]

    def _shifted_monotonic() -> float:
        return real_monotonic() + clock_offset[0]

    monkeypatch.setattr("workbench.qa_engine.qa_contract_guard.time.monotonic", _shifted_monotonic)
    monkeypatch.setattr("workbench.qa_engine.freehand_adapter.time.monotonic", _shifted_monotonic)
    status = detect_sandbox_status()
    if not status.available:
        pytest.skip("OS sandbox unavailable")

    data_dir, scopes = _make_mini_domain(tmp_path)

    class _SlowBadDraftProvider(fh_providers.Chat):
        def __init__(self) -> None:
            self.calls = 0

        def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
            self.calls += 1
            # Deterministically exhaust the remaining deadline budget right after turn 1
            clock_offset[0] += 60.0
            return {
                "output": {"role": "assistant", "content": "含悬空引用 [1]，且泄露 citations.json。"},
                "usage": {"input_tokens": 50, "output_tokens": 15},
                "model": "mock-model-v1",
                "status": "completed",
            }

    prov = _SlowBadDraftProvider()
    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=REPO_ROOT,
            scopes=scopes,
            messages=[{"role": "user", "content": "测试截止时间拦截自愈"}],
            runtime_llm=_online_dummy_llm(),
            web_search_enabled=False,
            provider_override=prov,
            harness_variant="v2",
            deadline_monotonic=real_monotonic() + 30.0,
        )
    )
    assert prov.calls == 1, "Self-heal should not invoke a second model call when deadline budget is exhausted"
    joined = "".join(frames)
    assert "hard deadline" in joined.lower() or '"stop_reason": "cancelled"' in joined

