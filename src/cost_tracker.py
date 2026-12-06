"""Token and USD cost tracking across all Gemini API stages."""

from dataclasses import dataclass, field
from typing import Any, Dict, List

# Published per-1M-token USD rates (2026)
MODEL_PRICING_USD = {
    "gemini-3.5-flash-lite": {
        "text_input": 0.25,
        "audio_input": 0.50,
        "cached_input": 0.025,
        "output": 1.50,
    },
    "gemini-3.8-flash": {
        "text_input": 0.75,
        "audio_input": 1.50,
        "cached_input": 0.075,
        "output": 3.75,
    },
    "gemini-3.1-pro": {
        "text_input": 2.00,
        "audio_input": 2.00,
        "cached_input": 0.20,
        "output": 12.00,
    },
    "gemini-2.5-flash": {
        "text_input": 0.30,
        "audio_input": 1.00,
        "cached_input": 0.03,
        "output": 2.50,
    },
    "gemini-2.5-flash-lite": {
        "text_input": 0.10,
        "audio_input": 0.30,
        "cached_input": 0.01,
        "output": 0.40,
    },
    "gemini-2.5-pro": {
        "text_input": 1.25,
        "audio_input": 1.25,
        "cached_input": 0.125,
        "output": 10.00,
    },
    "gemini-3.8-live": {
        "text_input": 0.75,
        "audio_input": 3.00,
        "cached_input": 0.075,
        "output": 12.00,
    },
}


def _get_rates(model_name: str) -> Dict[str, float]:
    clean = (model_name or "").replace("models/", "").lower()
    for key, rates in MODEL_PRICING_USD.items():
        if key in clean:
            return rates
    return MODEL_PRICING_USD["gemini-3.5-flash-lite"]


def compute_usage_cost(model_name: str, usage_metadata: Any, has_audio_input: bool = False) -> Dict[str, Any]:
    """Compute token counts and USD cost from a google-genai usage_metadata object."""
    if not usage_metadata:
        return {
            "input_tokens": 0,
            "audio_tokens": 0,
            "cached_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        }

    prompt_tokens = getattr(usage_metadata, "prompt_token_count", 0) or 0
    cached_tokens = getattr(usage_metadata, "cached_content_token_count", 0) or 0
    candidates_tokens = getattr(usage_metadata, "candidates_token_count", 0) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", 0) or 0
    output_tokens = candidates_tokens + thoughts_tokens

    audio_tokens = 0
    details = getattr(usage_metadata, "prompt_tokens_details", None) or []
    for d in details:
        modality = str(getattr(d, "modality", "")).upper()
        if "AUDIO" in modality:
            audio_tokens += getattr(d, "token_count", 0) or 0

    text_input_tokens = max(0, prompt_tokens - cached_tokens - audio_tokens)
    rates = _get_rates(model_name)

    cost_usd = (
        (text_input_tokens / 1_000_000) * rates["text_input"]
        + (audio_tokens / 1_000_000) * rates["audio_input"]
        + (cached_tokens / 1_000_000) * rates["cached_input"]
        + (output_tokens / 1_000_000) * rates["output"]
    )

    return {
        "input_tokens": text_input_tokens,
        "audio_tokens": audio_tokens,
        "cached_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
    }


@dataclass
class CostTracker:
    events: List[Dict[str, Any]] = field(default_factory=list)

    def add_event(self, stage: str, model: str, usage_metadata: Any, has_audio: bool = False) -> None:
        info = compute_usage_cost(model, usage_metadata, has_audio_input=has_audio)
        self.events.append({"stage": stage, "model": model, **info})

    def add_manual_event(self, stage: str, model: str, cost_usd: float, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.events.append(
            {
                "stage": stage,
                "model": model,
                "input_tokens": input_tokens,
                "audio_tokens": 0,
                "cached_tokens": 0,
                "output_tokens": output_tokens,
                "cost_usd": cost_usd,
            }
        )

    def summary(self) -> Dict[str, Any]:
        by_stage: Dict[str, float] = {}
        total_in = 0
        total_audio = 0
        total_out = 0
        total_usd = 0.0
        for ev in self.events:
            st_name = ev["stage"]
            by_stage[st_name] = by_stage.get(st_name, 0.0) + ev["cost_usd"]
            total_in += ev["input_tokens"]
            total_audio += ev["audio_tokens"]
            total_out += ev["output_tokens"]
            total_usd += ev["cost_usd"]
        return {
            "total_usd": total_usd,
            "total_input_tokens": total_in,
            "total_audio_tokens": total_audio,
            "total_output_tokens": total_out,
            "by_stage": by_stage,
            "events": self.events,
        }
