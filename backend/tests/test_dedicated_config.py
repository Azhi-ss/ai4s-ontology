"""Tests for dedicated `~/.ai4s-ontology/` (with `~/.ontology-workbench/` fallback & `ONTOLOGY_CONFIG_DIR`) config."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest

from workbench.extraction.job_prompts_and_stub import resolve_extraction_llm
from workbench.qa_engine.llm_config import (
    resolve_runtime_llm,
    resolve_workbench_config_dir,
)
from workbench.qa_engine.search_config import (
    SSRFBlockedError,
    resolve_tavily_api_key,
    validate_public_http_url_and_dns,
)


def _clear_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "ONTOLOGY_LLM_OFFLINE",
        "ONTOLOGY_LLM_BASE_URL",
        "WORKBENCH_LLM_BASE_URL",
        "OPENAI_BASE_URL",
        "ONTOLOGY_LLM_API_KEY",
        "WORKBENCH_LLM_API_KEY",
        "OPENAI_API_KEY",
        "ONTOLOGY_LLM_MODEL",
        "WORKBENCH_LLM_MODEL",
        "OPENAI_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)


def _write_pi_agent_fixture(home_dir: Path) -> None:
    pi_dir = home_dir / ".pi" / "agent"
    pi_dir.mkdir(parents=True, exist_ok=True)
    (pi_dir / "settings.json").write_text(
        json.dumps(
            {
                "defaultProvider": "local-proxy",
                "defaultModel": "proxy-only-model",
            }
        ),
        encoding="utf-8",
    )
    (pi_dir / "models.json").write_text(
        json.dumps(
            {
                "providers": {
                    "local-proxy": {
                        "api": "openai-completions",
                        "name": "Local Proxy",
                        "baseUrl": "http://127.0.0.1:3425/v1",
                        "apiKey": "sk-pi-proxy-secret",
                        "models": [{"id": "proxy-only-model", "name": "Proxy Model"}],
                    }
                }
            }
        ),
        encoding="utf-8",
    )


def test_resolve_workbench_config_dir_default_and_expanduser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ONTOLOGY_CONFIG_DIR", raising=False)
    # 1. Neither exists -> defaults to ~/.ai4s-ontology
    assert resolve_workbench_config_dir() == tmp_path / ".ai4s-ontology"

    # 2. Only legacy ~/.ontology-workbench exists -> automatic fallback
    legacy_dir = tmp_path / ".ontology-workbench"
    legacy_dir.mkdir()
    assert resolve_workbench_config_dir() == legacy_dir

    # 3. Both exist -> prefers ~/.ai4s-ontology
    primary_dir = tmp_path / ".ai4s-ontology"
    primary_dir.mkdir()
    assert resolve_workbench_config_dir() == primary_dir

    # 4. Explicit ONTOLOGY_CONFIG_DIR always takes highest priority
    monkeypatch.setenv("ONTOLOGY_CONFIG_DIR", "~/custom-wb-cfg")
    assert resolve_workbench_config_dir() == tmp_path / "custom-wb-cfg"


def test_default_data_and_corpus_dir_fallback_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workbench.config import _resolve_default_corpus_dir, _resolve_default_data_dir

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    fake_repo = tmp_path / "projects" / "ai4s-ontology"
    fake_repo.mkdir(parents=True)

    # Neither exists -> prefers ai4s-ontology-*
    assert _resolve_default_data_dir(fake_repo) == tmp_path / "projects" / "ai4s-ontology-data"
    assert _resolve_default_corpus_dir(fake_repo) == tmp_path / "projects" / "ai4s-ontology-corpus"

    # Only legacy directories exist -> seamless fallback
    legacy_data = tmp_path / "projects" / "ontology-workbench-data"
    legacy_corpus = tmp_path / "projects" / "ontology-workbench-corpus"
    legacy_data.mkdir()
    legacy_corpus.mkdir()
    assert _resolve_default_data_dir(fake_repo) == legacy_data
    assert _resolve_default_corpus_dir(fake_repo) == legacy_corpus

    # Primary ai4s-ontology-* directories exist -> preferred over legacy
    primary_data = tmp_path / "projects" / "ai4s-ontology-data"
    primary_corpus = tmp_path / "projects" / "ai4s-ontology-corpus"
    primary_data.mkdir()
    primary_corpus.mkdir()
    assert _resolve_default_data_dir(fake_repo) == primary_data
    assert _resolve_default_corpus_dir(fake_repo) == primary_corpus


def test_workbench_models_json_isolates_pi_agent_and_masks_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_llm_env(monkeypatch)
    fake_home = tmp_path / "home"
    _write_pi_agent_fixture(fake_home)
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    cfg_dir = tmp_path / "wb-config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ONTOLOGY_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("WB_TEST_KEY", "sk-env-ref-secret-xyz")

    (cfg_dir / "models.json").write_text(
        json.dumps(
            {
                "defaultProvider": "gpugeek",
                "defaultModel": "DeepSeek-V4.1-Flash",
                "providers": {
                    "gpugeek": {
                        "api": "openai-completions",
                        "name": "GpuGeek",
                        "baseUrl": "https://api.gpugeek.com/v1",
                        "apiKey": "sk-wb-gpugeek-secret-123",
                        "models": [
                            {"id": "DeepSeek-V4.1-Flash", "contextWindow": 131072}
                        ],
                    },
                    "gpugeek-responses": {
                        "api": "openai-responses",
                        "name": "GpuGeek (Responses)",
                        "baseUrl": "https://api.gpugeek.com/v1",
                        "apiKey": "$WB_TEST_KEY",
                        "models": [{"id": "gpt-6.1-sol"}],
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    resolved = resolve_runtime_llm(data_dir)
    assert resolved.online is True
    assert resolved.mode == "auto"
    assert resolved.source == "workbench_config"
    assert resolved.provider_id == "gpugeek"
    assert resolved.model == "DeepSeek-V4.1-Flash"
    assert resolved.api_key == "sk-wb-gpugeek-secret-123"
    assert resolved.context_window == 131072

    cand_providers = {c.provider_id for c in resolved.candidate_models}
    assert cand_providers == {"gpugeek", "gpugeek-responses"}
    assert "local-proxy" not in cand_providers
    assert all("127.0.0.1:3425" not in c.base_url for c in resolved.candidate_models)

    public_json = json.dumps(resolved.to_public_dict())
    assert "sk-wb-gpugeek-secret-123" not in public_json
    assert "sk-env-ref-secret-xyz" not in public_json
    assert resolved.to_public_dict()["has_api_key"] is True

    # Extraction module shares resolve_runtime_llm and benefits automatically
    ext_cfg, ext_extra = resolve_extraction_llm(data_dir)
    assert ext_cfg.source == "workbench_config"
    assert ext_cfg.provider_id == "gpugeek"
    assert ext_extra == {"thinking": {"type": "disabled"}}


def test_llm_priority_offline_and_env_override_workbench_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_llm_env(monkeypatch)
    cfg_dir = tmp_path / "wb-config"
    cfg_dir.mkdir()
    monkeypatch.setenv("ONTOLOGY_CONFIG_DIR", str(cfg_dir))
    (cfg_dir / "models.json").write_text(
        json.dumps(
            {
                "defaultProvider": "gpugeek",
                "defaultModel": "DeepSeek-V4.1-Flash",
                "providers": {
                    "gpugeek": {
                        "api": "openai-completions",
                        "baseUrl": "https://api.gpugeek.com/v1",
                        "apiKey": "sk-wb-secret",
                        "models": [{"id": "DeepSeek-V4.1-Flash"}],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    # 1. force_offline / ONTOLOGY_LLM_OFFLINE wins
    off_req = resolve_runtime_llm(data_dir, force_offline=True)
    assert off_req.online is False
    assert off_req.source == "request_offline"

    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    off_env = resolve_runtime_llm(data_dir)
    assert off_env.online is False
    assert off_env.source == "env_offline"
    monkeypatch.delenv("ONTOLOGY_LLM_OFFLINE")

    # 2. Explicit env vars win over workbench models.json
    monkeypatch.setenv("ONTOLOGY_LLM_BASE_URL", "https://env.example.com/v1")
    monkeypatch.setenv("ONTOLOGY_LLM_API_KEY", "sk-env-override")
    monkeypatch.setenv("ONTOLOGY_LLM_MODEL", "env-model")
    env_cfg = resolve_runtime_llm(data_dir)
    assert env_cfg.online is True
    assert env_cfg.source == "env"
    assert env_cfg.model == "env-model"


def test_missing_or_empty_workbench_models_falls_back_to_pi_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_llm_env(monkeypatch)
    fake_home = tmp_path / "home"
    _write_pi_agent_fixture(fake_home)
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    empty_cfg = tmp_path / "missing-wb-cfg"
    monkeypatch.setenv("ONTOLOGY_CONFIG_DIR", str(empty_cfg))
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    resolved = resolve_runtime_llm(data_dir)
    assert resolved.online is True
    assert resolved.source == "pi_agent_settings"
    assert resolved.provider_id == "local-proxy"
    assert resolved.model == "proxy-only-model"


def test_search_json_tavily_fallback_and_ssrf_redline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "wb-config"
    cfg_dir.mkdir()
    monkeypatch.setenv("ONTOLOGY_CONFIG_DIR", str(cfg_dir))
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    # Without search.json
    assert resolve_tavily_api_key() == ""

    # With search.json tavilyApiKey + ssrf.allowRanges attempting to sneak in private/loopback CIDRs
    (cfg_dir / "search.json").write_text(
        json.dumps(
            {
                "tavilyApiKey": "tvly-from-search-json",
                "ssrf": {
                    "allowRanges": [
                        "198.18.0.0/15",
                        "198.51.100.0/24",
                        "127.0.0.0/8",
                        "10.0.0.0/8",
                        "172.16.0.0/12",
                        "192.168.0.0/16",
                        "169.254.0.0/16",
                        "0.0.0.0/0",
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    assert resolve_tavily_api_key() == "tvly-from-search-json"

    # Env TAVILY_API_KEY overrides search.json
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-from-env")
    assert resolve_tavily_api_key() == "tvly-from-env"
    monkeypatch.delenv("TAVILY_API_KEY")

    def _mock_dns(ip: str) -> Any:
        def _getaddrinfo(host: str, port: int, proto: int = 0) -> list[Any]:
            return [(socket.AF_INET, socket.SOCK_STREAM, proto, "", (ip, port))]

        return _getaddrinfo

    # Allowed TUN / allowRanges IP via DNS passes
    for safe_tun_ip in ("198.18.0.10", "198.51.100.42"):
        monkeypatch.setattr(socket, "getaddrinfo", _mock_dns(safe_tun_ip))
        _, ips = validate_public_http_url_and_dns("https://example.com/paper")
        assert ips == [safe_tun_ip]

    # Raw IP literal in TUN range is still blocked
    with pytest.raises(SSRFBlockedError):
        validate_public_http_url_and_dns("http://198.18.0.10/secret")

    # Hard SSRF redlines MUST stay blocked even when listed in ssrf.allowRanges
    for forbidden_ip in (
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
    ):
        monkeypatch.setattr(socket, "getaddrinfo", _mock_dns(forbidden_ip))
        with pytest.raises(SSRFBlockedError):
            validate_public_http_url_and_dns("https://evil.example.com/metadata")
