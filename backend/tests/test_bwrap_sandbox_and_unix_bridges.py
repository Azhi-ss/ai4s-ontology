"""Unit tests for Linux bubblewrap (`bwrap`) sandbox builders and Unix-socket loopback bridges."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from workbench.extraction import sandbox as ext_sandbox
from workbench.extraction import sandbox_cli
from workbench.extraction.review_bridge import ExtractionLoopbackBridge
from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine import llm_config
from workbench.qa_engine import sandbox as qa_sandbox
from workbench.qa_engine.web_search_bridge import (
    QaSearchLoopbackBridge,
    write_qa_search_cli,
)


def test_detect_sandbox_status_prefers_bwrap_on_linux(monkeypatch):
    monkeypatch.delenv("WORKBENCH_SANDBOX", raising=False)
    monkeypatch.setattr(qa_sandbox.platform, "system", lambda: "Linux")
    monkeypatch.setattr(qa_sandbox, "probe_bwrap_available", lambda: (True, "ok"))

    status = qa_sandbox.detect_sandbox_status()
    assert status.available is True
    assert status.backend == "bwrap"

    # Fail-closed when bwrap probe fails and docker is absent
    monkeypatch.setattr(qa_sandbox, "probe_bwrap_available", lambda: (False, "no userns"))
    monkeypatch.setattr(qa_sandbox.shutil, "which", lambda _name: None)
    status_fail = qa_sandbox.detect_sandbox_status()
    assert status_fail.available is False
    assert status_fail.backend == "unavailable"
    assert "no userns" in status_fail.label


def test_build_bwrap_argv_masks_secrets_scopes_and_mounts_socket(tmp_path: Path):
    repo_root = tmp_path / "repo"
    (repo_root / "backend").mkdir(parents=True)
    (repo_root / ".env").write_text("WORKBENCH_LLM_API_KEY=secret\n", encoding="utf-8")

    data_dir = tmp_path / "data"
    (data_dir / ".workbench").mkdir(parents=True)
    (data_dir / ".git").mkdir(parents=True)
    (data_dir / "domains" / "allowed" / "v1").mkdir(parents=True)
    (data_dir / "domains" / "secret_domain" / "v1").mkdir(parents=True)

    sess_dir = data_dir / ".workbench" / "sessions" / "s1"
    sess_dir.mkdir(parents=True)
    (sess_dir / "CATALOG.md").write_text("# catalog\n", encoding="utf-8")
    (sess_dir / "qa_search.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    trace_dir = sess_dir / "trace"
    trace_dir.mkdir()
    sock = tmp_path / "bridge.sock"
    sock.write_text("", encoding="utf-8")

    # External corpus_dir (Docker /corpus layout) + nested corpus_dir inside data_dir
    ext_corpus = tmp_path / "corpus"
    ext_corpus.mkdir()
    (ext_corpus / "secret.pdf").write_text("pdf", encoding="utf-8")

    argv = qa_sandbox.build_bwrap_argv(
        ["/bin/bash", "-c", "echo hi"],
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sess_dir.resolve(),
        corpus_dir=ext_corpus,
        trace_dir=trace_dir.resolve(),
        allowed_scopes=[{"domain_id": "allowed", "version": "v1"}],
        bridge_socket_path=sock,
    )

    assert "--unshare-net" in argv
    assert "--die-with-parent" in argv
    # .env masked to /dev/null
    joined = " ".join(argv)
    assert f"--ro-bind /dev/null {(repo_root / '.env').resolve()}" in joined
    # External corpus_dir must NOT be mounted into bwrap at all
    assert str(ext_corpus.resolve()) not in joined
    # .workbench masked via a mode-0111 tmpfs (unlistable) and .git via a mode-000 tmpfs, before session rw bind
    wb_idx = argv.index(str((data_dir / ".workbench").resolve()))
    sess_bind_idx = len(argv) - 1 - argv[::-1].index(str(sess_dir.resolve()))
    assert wb_idx < sess_bind_idx
    assert f"--tmpfs {(data_dir / '.git').resolve()}" in joined
    assert f"--tmpfs {(data_dir / 'domains' / 'secret_domain').resolve()}" in joined
    assert f"--ro-bind {(sess_dir / 'CATALOG.md').resolve()} {(sess_dir / 'CATALOG.md').resolve()}" in joined
    assert f"--tmpfs {trace_dir.resolve()}" in joined
    assert f"--bind {sock.resolve()} {qa_sandbox.BWRAP_QA_BRIDGE_SOCKET}" in joined

    # Also verify nested corpus_dir inside data_dir is masked via --tmpfs without crashing
    nested_corpus = data_dir / "raw_corpus"
    nested_corpus.mkdir()
    argv_nested = qa_sandbox.build_bwrap_argv(
        ["/bin/bash", "-c", "echo hi"],
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sess_dir.resolve(),
        corpus_dir=nested_corpus,
        allowed_scopes=[{"domain_id": "allowed", "version": "v1"}],
    )
    assert f"--tmpfs {nested_corpus.resolve()}" in " ".join(argv_nested)


def test_build_extraction_bwrap_argv_isolates_workspace_and_masks_vault(tmp_path: Path):
    repo_root = tmp_path / "repo"
    (repo_root / "backend").mkdir(parents=True)
    sess_dir = tmp_path / "ext_session"
    sess_dir.mkdir()
    (sess_dir / "baseline").mkdir()
    (sess_dir / "prompt.md").write_text("prompt", encoding="utf-8")
    (sess_dir / "extraction_cli.py").write_text("# cli", encoding="utf-8")
    trace_dir = sess_dir / ".trace"
    trace_dir.mkdir()
    vault_dir = sess_dir / ".vault"
    vault_dir.mkdir()
    sock = tmp_path / "ext.sock"
    sock.write_text("", encoding="utf-8")

    argv = ext_sandbox.build_extraction_bwrap_argv(
        ["/bin/bash", "-c", "pwd"],
        repo_root=repo_root,
        session_dir=sess_dir,
        bridge_socket_path=sock,
        trace_dir=trace_dir,
        extra_deny_paths=[vault_dir],
    )
    joined = " ".join(argv)
    assert "--unshare-net" in argv
    assert f"--bind {sess_dir.resolve()} {sess_dir.resolve()}" in joined
    assert f"--ro-bind {(sess_dir / 'baseline').resolve()} {(sess_dir / 'baseline').resolve()}" in joined
    assert f"--tmpfs {trace_dir.resolve()}" in joined
    assert f"--tmpfs {vault_dir.resolve()}" in joined
    assert f"--bind {sock.resolve()} {ext_sandbox.BWRAP_EXTRACTION_BRIDGE_SOCKET}" in joined


def test_qa_search_bridge_unix_socket_roundtrip(tmp_path: Path):
    bridge = QaSearchLoopbackBridge(enabled=True, stub_mode=True, use_unix_socket=True)
    bridge.start()
    try:
        assert bridge.socket_path is not None and bridge.socket_path.exists()
        cli_path = write_qa_search_cli(tmp_path)
        env = {
            **os.environ,
            "QA_SEARCH_BRIDGE_URL": f"unix://{bridge.socket_path}",
            "QA_SEARCH_BRIDGE_TOKEN": bridge.token,
        }
        proc = subprocess.run(
            [sys.executable, str(cli_path), "search", "solid electrolyte"],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["ok"] is True
        assert payload.get("hits") or payload.get("items") or payload.get("results") or bridge.search_calls
    finally:
        sock_dir = bridge.socket_path.parent if bridge.socket_path else None
        bridge.stop()
        if sock_dir is not None:
            assert not sock_dir.exists()


def test_extraction_bridge_unix_socket_roundtrip(tmp_path: Path, monkeypatch):
    workspace = tmp_path / "ws"
    audit = tmp_path / "audit"
    workspace.mkdir()
    audit.mkdir()
    baseline = OntologyBundle(
        domain_id="demo",
        domain_name="Demo",
        version="v1.0.0",
        sha256="0" * 64,
    )
    runtime = llm_config.RuntimeLlmConfig(
        online=False,
        mode="offline",
        source="test",
        provider_id="none",
        model="stub",
    )
    bridge = ExtractionLoopbackBridge(
        workspace_dir=workspace,
        audit_dir=audit,
        baseline_bundle=baseline,
        topic_prompt="demo",
        runtime_llm=runtime,
        stub_mode=True,
        use_unix_socket=True,
    )
    bridge.start()
    try:
        assert bridge.socket_path is not None and bridge.socket_path.exists()
        monkeypatch.setenv("EXTRACTION_BRIDGE_URL", f"unix://{bridge.socket_path}")
        monkeypatch.setenv("EXTRACTION_BRIDGE_TOKEN", bridge.token)
        res = sandbox_cli._bridge_post("/lit/search", {"query": "battery separator", "limit": 3})
        assert res["ok"] is True
        assert len(bridge.search_calls) == 1
    finally:
        sock_dir = bridge.socket_path.parent if bridge.socket_path else None
        bridge.stop()
        if sock_dir is not None:
            assert not sock_dir.exists()


def test_build_docker_argv_and_strict_docker_argv_mask_workbench_and_dotenv(tmp_path: Path):
    repo_root = tmp_path / "repo"
    (repo_root / "backend").mkdir(parents=True)
    (repo_root / ".env").write_text("WORKBENCH_AUTH_SECRET=super-secret\n", encoding="utf-8")

    data_dir = tmp_path / "data"
    (data_dir / ".workbench").mkdir(parents=True)
    (data_dir / ".workbench" / "auth_secret").write_text("hmac-secret\n", encoding="utf-8")
    (data_dir / ".git").mkdir(parents=True)
    (data_dir / "domains" / "allowed" / "v1").mkdir(parents=True)

    sess_dir = data_dir / ".workbench" / "sessions" / "s1"
    sess_dir.mkdir(parents=True)

    # 1. Standard build_docker_argv masks entire /data/.workbench and /app/.env
    d_argv = qa_sandbox.build_docker_argv(
        "echo hi",
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sess_dir.resolve(),
        allowed_scopes=[{"domain_id": "allowed", "version": "v1"}],
    )
    assert "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000" in d_argv
    assert "/dev/null:/app/.env:ro" in d_argv
    # Ensure /app/.env mask appears after /app mount
    assert d_argv.index(f"{repo_root.resolve()}:/app:ro") < d_argv.index("/dev/null:/app/.env:ro")

    # 2. Strict FreeHand build_strict_docker_argv also masks /data/.workbench and /app/.env
    sd_argv = qa_sandbox.build_strict_docker_argv(
        ["/bin/bash", "-lc", "echo hi"],
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sess_dir.resolve(),
        allowed_scopes=[{"domain_id": "allowed", "version": "v1"}],
    )
    assert "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000" in sd_argv
    assert "/dev/null:/app/.env:ro" in sd_argv
    assert sd_argv.index(f"{repo_root.resolve()}:/app:ro") < sd_argv.index("/dev/null:/app/.env:ro")

    # 3. When .env does not exist, Docker builders do not inject a broken /app/.env mount
    (repo_root / ".env").unlink()
    d_no_env = qa_sandbox.build_docker_argv(
        "echo hi",
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sess_dir.resolve(),
    )
    sd_no_env = qa_sandbox.build_strict_docker_argv(
        ["/bin/bash", "-c", "echo hi"],
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sess_dir.resolve(),
    )
    assert "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000" in d_no_env
    assert "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000" in sd_no_env
    assert "/dev/null:/app/.env:ro" not in d_no_env
    assert "/dev/null:/app/.env:ro" not in sd_no_env
