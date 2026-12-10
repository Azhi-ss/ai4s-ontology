"""Platform configuration settings loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_DATA_DIR = Path("/Users/dp/Projects/ontology-workbench-data")
DEFAULT_CORPUS_DIR = Path("/Users/dp/.orca/bots/ontology-workbench/corpus")
DEFAULT_OWNER_NAME = "dp"
DEFAULT_OWNER_EMAIL = "dp@dpdeMacBook-Pro-5.local"
DEFAULT_LLM_MODEL = "gpt-4o-mini"


def _compute_repo_root() -> Path:
    """Return the platform code repository root (/Users/dp/Projects/ontology-workbench)."""
    return Path(__file__).resolve().parents[2]


class WorkbenchSettings(BaseModel):
    """Runtime settings for Ontology Workbench (ADR 0009, 0010, 0012)."""

    data_dir: Path = DEFAULT_DATA_DIR
    corpus_dir: Path = DEFAULT_CORPUS_DIR
    owner_name: str = DEFAULT_OWNER_NAME
    owner_email: str = DEFAULT_OWNER_EMAIL
    trust_actor_headers: bool = False
    repo_root: Path = Field(default_factory=_compute_repo_root)
    frontend_dist_dir: Path | None = None
    echarts_bundle_path: Path | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = DEFAULT_LLM_MODEL

    def model_post_init(self, __context: object) -> None:
        if self.frontend_dist_dir is None:
            self.frontend_dist_dir = self.repo_root / "frontend" / "dist"
        if self.echarts_bundle_path is None:
            self.echarts_bundle_path = (
                self.repo_root
                / "frontend"
                / "node_modules"
                / "echarts"
                / "dist"
                / "echarts.min.js"
            )

    @classmethod
    def from_env(cls) -> WorkbenchSettings:
        """Load settings from process environment variables with safe defaults."""
        repo_root = _compute_repo_root()
        raw_data_dir = os.environ.get("ONTOLOGY_DATA_DIR", "").strip()
        data_dir = Path(raw_data_dir) if raw_data_dir else DEFAULT_DATA_DIR

        raw_corpus_dir = (
            os.environ.get("ONTOLOGY_CORPUS_DIR", "").strip()
            or os.environ.get("WORKBENCH_CORPUS_DIR", "").strip()
        )
        corpus_dir = Path(raw_corpus_dir) if raw_corpus_dir else DEFAULT_CORPUS_DIR

        owner_name = os.environ.get("WORKBENCH_OWNER", "").strip() or DEFAULT_OWNER_NAME
        owner_email = (
            os.environ.get("WORKBENCH_OWNER_EMAIL", "").strip() or DEFAULT_OWNER_EMAIL
        )
        trust_actor_headers = os.environ.get("WORKBENCH_TRUST_ACTOR_HEADERS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }

        raw_dist = os.environ.get("WORKBENCH_FRONTEND_DIST_DIR", "").strip()
        frontend_dist_dir = Path(raw_dist) if raw_dist else repo_root / "frontend" / "dist"

        raw_echarts = os.environ.get("WORKBENCH_ECHARTS_PATH", "").strip()
        echarts_bundle_path = (
            Path(raw_echarts)
            if raw_echarts
            else repo_root
            / "frontend"
            / "node_modules"
            / "echarts"
            / "dist"
            / "echarts.min.js"
        )

        llm_base_url = os.environ.get("WORKBENCH_LLM_BASE_URL", "").strip() or None
        llm_api_key = os.environ.get("WORKBENCH_LLM_API_KEY", "").strip() or None
        llm_model = os.environ.get("WORKBENCH_LLM_MODEL", "").strip() or DEFAULT_LLM_MODEL

        return cls(
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            owner_name=owner_name,
            owner_email=owner_email,
            trust_actor_headers=trust_actor_headers,
            repo_root=repo_root,
            frontend_dist_dir=frontend_dist_dir,
            echarts_bundle_path=echarts_bundle_path,
            llm_base_url=llm_base_url,
            llm_api_key=llm_api_key,
            llm_model=llm_model,
        )


def get_settings() -> WorkbenchSettings:
    """FastAPI dependency and helper returning current environment settings."""
    return WorkbenchSettings.from_env()
