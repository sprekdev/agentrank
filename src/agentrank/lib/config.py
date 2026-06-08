# agentrank · https://sprek.dev
import os

from agentrank.models import AgentRankConfig


def get_config() -> AgentRankConfig:
    """Load config from environment variables with fallback to defaults."""
    kwargs: dict = {}

    if url := os.environ.get("AGENTRANK_API_URL"):
        kwargs["platform_api_url"] = url

    if install_dir := os.environ.get("AGENTRANK_INSTALL_DIR"):
        kwargs["install_dir"] = install_dir

    if rate_limit := os.environ.get("AGENTRANK_RATE_LIMIT"):
        kwargs["rate_limit_per_day"] = int(rate_limit)

    if github_account := os.environ.get("AGENTRANK_GITHUB_ACCOUNT"):
        kwargs["github_account"] = github_account

    return AgentRankConfig(**kwargs)
