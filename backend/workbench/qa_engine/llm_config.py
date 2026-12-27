"""OpenAI-compatible LLM configuration and pricing metadata loader (zero key leakage)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CandidateModel:
    """Public metadata for an OpenAI-compatible model (never stores secret credentials)."""

    id: str
    provider_id: str
    provider_name: str
    model: str
    label: str
    base_url: str
    context_window: int = 128000
    input_cost_per_1m: float | None = None
    output_cost_per_1m: float | None = None


@dataclass(frozen=True)
class RuntimeLlmConfig:
    """In-memory resolved runtime configuration (api_key stays private to backend)."""

    online: bool
    mode: str
    source: str
    provider_id: str | None = None
    base_url: str | None = None
    model: str = "deterministic-bash-agent"
    api_key: str | None = field(default=None, repr=False)
    context_window: int = 128000
    input_cost_per_1m: float | None = None
    output_cost_per_1m: float | None = None
    candidate_models: tuple[CandidateModel, ...] = ()

    @property
    def pricing_known(self) -> bool:
        return (
            self.input_cost_per_1m is not None and self.output_cost_per_1m is not None
        )

    def to_public_dict(self) -> dict[str, Any]:
        """Return strictly masked configuration safe for frontend API responses."""
        return {
            "online": self.online,
            "mode": self.mode,
            "source": self.source,
            "provider_id": self.provider_id,
            "base_url": self.base_url,
            "model": self.model,
            "has_api_key": bool(self.api_key),
            "context_window": self.context_window,
            "pricing_known": self.pricing_known,
            "candidate_models": [
                {
                    "id": c.id,
                    "provider_id": c.provider_id,
                    "provider_name": c.provider_name,
                    "model": c.model,
                    "label": c.label,
                    "base_url": c.base_url,
                    "context_window": c.context_window,
                    "pricing_known": (
                        c.input_cost_per_1m is not None
                        and c.output_cost_per_1m is not None
                    ),
                }
                for c in self.candidate_models
            ],
        }


def _truthy(val: str | None) -> bool:
    return (val or "").strip().lower() in {"1", "true", "yes", "on"}


def resolve_workbench_config_dir() -> Path:
    """Resolve dedicated config dir (`ONTOLOGY_CONFIG_DIR`, `~/.ai4s-ontology`, or legacy `~/.ontology-workbench`)."""
    raw = (os.environ.get("ONTOLOGY_CONFIG_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    primary = Path.home() / ".ai4s-ontology"
    legacy = Path.home() / ".ontology-workbench"
    if primary.exists():
        return primary
    if legacy.exists():
        return legacy
    return primary


def _workbench_config_path(data_dir: Path) -> Path:
    return data_dir / ".workbench" / "llm_config.json"


def _read_json_if_exists(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def _env_price_override(model_id: str) -> tuple[float | None, float | None]:
    raw = (os.environ.get("ONTOLOGY_LLM_PRICE_JSON") or "").strip()
    if not raw:
        return None, None
    try:
        table = json.loads(raw)
        entry = table.get(model_id) if isinstance(table, dict) else None
        if isinstance(entry, dict):
            cin = entry.get("input")
            cout = entry.get("output")
            return (
                float(cin) if cin is not None else None,
                float(cout) if cout is not None else None,
            )
    except Exception:
        pass
    return None, None


_WORKBENCH_ALLOWED_APIS = frozenset({"openai-completions", "openai-responses"})
_PI_ALLOWED_APIS = frozenset({"openai-completions"})


def _parse_providers_payload(
    models_data: dict[str, Any],
    *,
    settings_data: dict[str, Any] | None = None,
    allowed_apis: frozenset[str] = _WORKBENCH_ALLOWED_APIS,
) -> tuple[
    str | None,
    str | None,
    dict[str, dict[str, Any]],
    list[CandidateModel],
]:
    """Parse OpenAI-compatible providers and default selection from models/settings JSON."""
    meta_src = settings_data if settings_data is not None else models_data
    default_provider = str(meta_src.get("defaultProvider") or "").strip() or None
    default_model = str(meta_src.get("defaultModel") or "").strip() or None

    raw_providers = models_data.get("providers")
    providers: dict[str, dict[str, Any]] = {}
    candidates: list[CandidateModel] = []

    if not isinstance(raw_providers, dict):
        return default_provider, default_model, providers, candidates

    for pid, prov in raw_providers.items():
        if not isinstance(prov, dict):
            continue
        if str(prov.get("api") or "").strip() not in allowed_apis:
            continue
        base_url = str(prov.get("baseUrl") or "").strip()
        api_key = str(prov.get("apiKey") or "").strip()
        if api_key.startswith("$"):
            api_key = os.environ.get(api_key[1:], "").strip()
        if not base_url or not api_key:
            continue
        prov_name = str(prov.get("name") or pid).strip()
        model_list = prov.get("models") if isinstance(prov.get("models"), list) else []
        model_meta: dict[str, dict[str, Any]] = {}
        model_ids: list[str] = []
        for item in model_list:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            model_ids.append(mid)
            ctx_win = int(item.get("contextWindow") or 128000)
            cost_obj = item.get("cost") if isinstance(item.get("cost"), dict) else {}
            in_cost = (
                float(cost_obj["input"]) if cost_obj.get("input") is not None else None
            )
            out_cost = (
                float(cost_obj["output"]) if cost_obj.get("output") is not None else None
            )
            ov_in, ov_out = _env_price_override(mid)
            if ov_in is not None and ov_out is not None:
                in_cost, out_cost = ov_in, ov_out
            model_meta[mid] = {
                "context_window": ctx_win,
                "in_cost": in_cost,
                "out_cost": out_cost,
            }
            mname = str(item.get("name") or mid).strip()
            candidates.append(
                CandidateModel(
                    id=f"{pid}:{mid}",
                    provider_id=pid,
                    provider_name=prov_name,
                    model=mid,
                    label=f"{prov_name} / {mname} ({mid})",
                    base_url=base_url,
                    context_window=ctx_win,
                    input_cost_per_1m=in_cost,
                    output_cost_per_1m=out_cost,
                )
            )
        providers[pid] = {
            "name": prov_name,
            "base_url": base_url,
            "api_key": api_key,
            "models": model_ids,
            "model_meta": model_meta,
        }

    return default_provider, default_model, providers, candidates


def _discover_workbench_providers(
    config_dir: Path | None = None,
) -> tuple[
    str | None,
    str | None,
    dict[str, dict[str, Any]],
    list[CandidateModel],
]:
    """Read dedicated `<config_dir>/models.json` for workbench providers."""
    target_dir = config_dir if config_dir is not None else resolve_workbench_config_dir()
    models_data = _read_json_if_exists(target_dir / "models.json")
    if not models_data:
        return None, None, {}, []
    return _parse_providers_payload(
        models_data,
        settings_data=None,
        allowed_apis=_WORKBENCH_ALLOWED_APIS,
    )


def _discover_pi_providers() -> tuple[
    str | None,
    str | None,
    dict[str, dict[str, Any]],
    list[CandidateModel],
]:
    """Read local ~/.pi/agent/{settings,models}.json for openai-completions providers."""
    pi_dir = Path.home() / ".pi" / "agent"
    settings_data = _read_json_if_exists(pi_dir / "settings.json")
    models_data = _read_json_if_exists(pi_dir / "models.json")
    return _parse_providers_payload(
        models_data,
        settings_data=settings_data,
        allowed_apis=_PI_ALLOWED_APIS,
    )


def discover_available_providers() -> tuple[
    str,
    str | None,
    str | None,
    dict[str, dict[str, Any]],
    list[CandidateModel],
]:
    """Return `(source, default_pid, default_model, providers, candidates)`, isolating `~/.pi/agent/` when workbench config is active."""
    wb_pid, wb_model, wb_provs, wb_cands = _discover_workbench_providers()
    if wb_provs:
        return "workbench_config", wb_pid, wb_model, wb_provs, wb_cands
    pi_pid, pi_model, pi_provs, pi_cands = _discover_pi_providers()
    return "pi_agent_settings", pi_pid, pi_model, pi_provs, pi_cands


def _make_online_config(
    *,
    mode: str,
    source: str,
    provider_id: str,
    base_url: str,
    model: str,
    api_key: str,
    cand_tuple: tuple[CandidateModel, ...],
    meta: dict[str, Any] | None = None,
) -> RuntimeLlmConfig:
    m = meta or {}
    ov_in, ov_out = _env_price_override(model)
    in_cost = ov_in if ov_in is not None else m.get("in_cost")
    out_cost = ov_out if ov_out is not None else m.get("out_cost")
    return RuntimeLlmConfig(
        online=True,
        mode=mode,
        source=source,
        provider_id=provider_id,
        base_url=base_url,
        model=model,
        api_key=api_key,
        context_window=int(m.get("context_window") or 128000),
        input_cost_per_1m=in_cost,
        output_cost_per_1m=out_cost,
        candidate_models=cand_tuple,
    )


def resolve_runtime_llm(
    data_dir: Path,
    *,
    force_offline: bool = False,
) -> RuntimeLlmConfig:
    """Resolve OpenAI-compatible runtime settings without leaking credentials."""
    auto_source, default_pid, default_model, providers, candidates = (
        discover_available_providers()
    )
    cand_tuple = tuple(candidates)

    if force_offline or _truthy(os.environ.get("ONTOLOGY_LLM_OFFLINE")):
        return RuntimeLlmConfig(
            online=False,
            mode="offline",
            source="env_offline" if not force_offline else "request_offline",
            model="deterministic-bash-agent",
            candidate_models=cand_tuple,
        )

    # Priority 1: Environment variables
    env_url = (
        os.environ.get("ONTOLOGY_LLM_BASE_URL")
        or os.environ.get("WORKBENCH_LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or ""
    ).strip()
    env_key = (
        os.environ.get("ONTOLOGY_LLM_API_KEY")
        or os.environ.get("WORKBENCH_LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip()
    env_model = (
        os.environ.get("ONTOLOGY_LLM_MODEL")
        or os.environ.get("WORKBENCH_LLM_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or ""
    ).strip()
    if env_url and env_key:
        return _make_online_config(
            mode="custom",
            source="env",
            provider_id="env",
            base_url=env_url,
            model=env_model or "gpt-4o-mini",
            api_key=env_key,
            cand_tuple=cand_tuple,
        )

    # Priority 2: Gitignored 0600 data-repo config
    saved = _read_json_if_exists(_workbench_config_path(data_dir))
    saved_mode = str(saved.get("mode") or "").strip().lower()
    if saved_mode == "offline":
        return RuntimeLlmConfig(
            online=False,
            mode="offline",
            source="workbench_config",
            model="deterministic-bash-agent",
            candidate_models=cand_tuple,
        )

    if saved_mode == "custom":
        s_url = str(saved.get("base_url") or "").strip()
        s_key = str(saved.get("api_key") or "").strip()
        s_model = str(saved.get("model") or "").strip() or "gpt-4o-mini"
        if s_url and s_key:
            return _make_online_config(
                mode="custom",
                source="workbench_config",
                provider_id="custom",
                base_url=s_url,
                model=s_model,
                api_key=s_key,
                cand_tuple=cand_tuple,
            )

    if saved_mode == "pi_candidate":
        sel_pid = str(saved.get("provider_id") or "").strip()
        sel_model = str(saved.get("model") or "").strip()
        prov = providers.get(sel_pid)
        if prov:
            chosen_model = sel_model or (
                prov["models"][0] if prov["models"] else default_model or ""
            )
            if chosen_model:
                return _make_online_config(
                    mode="pi_candidate",
                    source="workbench_config",
                    provider_id=sel_pid,
                    base_url=str(prov["base_url"]),
                    model=chosen_model,
                    api_key=str(prov["api_key"]),
                    cand_tuple=cand_tuple,
                    meta=prov["model_meta"].get(chosen_model),
                )

    # Priority 3: Dedicated config (~/.ai4s-ontology/models.json or legacy ~/.ontology-workbench/) or ~/.pi/agent/ fallback
    if providers:
        chosen_pid = (
            default_pid if default_pid in providers else next(iter(providers.keys()))
        )
        prov = providers[chosen_pid]
        prov_models: list[str] = list(prov.get("models") or [])
        chosen_model = (
            default_model
            if (default_model and (not prov_models or default_model in prov_models))
            else (prov_models[0] if prov_models else default_model or "gpt-4o-mini")
        )
        return _make_online_config(
            mode="auto",
            source=auto_source,
            provider_id=chosen_pid,
            base_url=str(prov["base_url"]),
            model=chosen_model,
            api_key=str(prov["api_key"]),
            cand_tuple=cand_tuple,
            meta=prov["model_meta"].get(chosen_model),
        )

    return RuntimeLlmConfig(
        online=False,
        mode="offline",
        source="offline_fallback",
        model="deterministic-bash-agent",
        candidate_models=cand_tuple,
    )


def get_public_agent_config(data_dir: Path) -> dict[str, Any]:
    """Return masked agent model status safe to send to frontend."""
    return resolve_runtime_llm(data_dir).to_public_dict()


def resolve_whitelisted_model_override(
    data_dir: Path,
    model_id: str | None,
    *,
    force_offline: bool = False,
) -> RuntimeLlmConfig:
    """Resolve an optional per-request whitelisted `model_id` (`auto`, `offline`, or `provider:model`) safely for any user role (P2-2)."""
    clean = (model_id or "").strip()
    if not clean or clean.lower() == "auto":
        return resolve_runtime_llm(data_dir, force_offline=force_offline)
    if force_offline or clean.lower() == "offline":
        _src, _dp, _dm, _provs, cands = discover_available_providers()
        return RuntimeLlmConfig(
            online=False,
            mode="offline",
            source="request_offline",
            model="deterministic-bash-agent",
            candidate_models=tuple(cands),
        )
    if clean.startswith("cand:"):
        clean = clean[5:].strip()
    _src, _dp, _dm, providers, candidates = discover_available_providers()
    cand_tuple = tuple(candidates)
    matched = next((c for c in candidates if c.id == clean), None)
    if matched is None:
        raise ValueError(f"不支持的模型选项 {model_id!r}：仅允许选择服务端已配置的白名单模型。")
    prov = providers.get(matched.provider_id)
    if not prov or not prov.get("api_key") or not prov.get("base_url"):
        raise ValueError(f"模型 {model_id!r} 对应的服务商凭证不可用。")
    return _make_online_config(
        mode="pi_candidate",
        source="request_model_override",
        provider_id=matched.provider_id,
        base_url=str(prov["base_url"]),
        model=matched.model,
        api_key=str(prov["api_key"]),
        cand_tuple=cand_tuple,
        meta=prov["model_meta"].get(matched.model),
    )


def save_workbench_llm_config(
    data_dir: Path, payload: dict[str, Any]
) -> dict[str, Any]:
    """Persist .workbench/llm_config.json with mode 0600 and return masked status."""
    cfg_path = _workbench_config_path(data_dir)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    existing = _read_json_if_exists(cfg_path)

    mode = str(payload.get("mode") or "auto").strip().lower()
    if mode not in {"auto", "offline", "pi_candidate", "custom"}:
        mode = "auto"

    if mode == "auto":
        if cfg_path.exists():
            cfg_path.unlink()
        return get_public_agent_config(data_dir)

    new_doc: dict[str, Any] = {"mode": mode}
    if mode == "pi_candidate":
        new_doc["provider_id"] = str(payload.get("provider_id") or "").strip()
        new_doc["model"] = str(payload.get("model") or "").strip()
    elif mode == "custom":
        new_doc["base_url"] = str(payload.get("base_url") or "").strip()
        new_doc["model"] = str(payload.get("model") or "").strip() or "gpt-4o-mini"
        incoming_key = str(payload.get("api_key") or "").strip()
        new_doc["api_key"] = incoming_key or str(existing.get("api_key") or "").strip()

    cfg_path.write_text(
        json.dumps(new_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(cfg_path, 0o600)
    return get_public_agent_config(data_dir)
