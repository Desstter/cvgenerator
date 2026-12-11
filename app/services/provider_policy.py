"""Single routing policy for the web, CLI, examples and MCP. No cross-provider retries."""
import json
from pathlib import Path

from app.config import settings


class ProviderPolicyError(ValueError):
    pass


def openai_model(provider: str | None = None, model: str | None = None) -> str:
    """Validate on every call, including PDF import. A campaign may pin an OpenAI model."""
    if any(value.strip().lower() != "openai" for value in (provider or "openai", settings.ai_provider)):
        raise ProviderPolicyError("Only OpenAI is enabled. No data was sent.")
    campaign = {}
    if settings.cv_workspace:
        path = Path(settings.cv_workspace) / "campaign.json"
        if path.is_file():
            campaign = json.loads(path.read_text(encoding="utf-8-sig"))
            if (campaign.get("provider") != "openai"
                    or campaign.get("permissions", {}).get("authorized_ai_provider") != "openai"):
                raise ProviderPolicyError("The campaign must select and authorize OpenAI before generation.")
    pinned = campaign.get("model")
    if pinned and model and pinned != model:
        raise ProviderPolicyError("The requested model conflicts with the pinned campaign model.")
    selected = pinned or model or settings.openai_model
    if not isinstance(selected, str) or not selected.startswith("gpt-"):
        raise ProviderPolicyError("Expected an OpenAI GPT model ID.")
    return selected
