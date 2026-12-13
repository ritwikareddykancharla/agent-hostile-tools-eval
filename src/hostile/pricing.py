"""Prices used to turn Bedrock token counts into dollars (USD per 1M tokens).

Same sources as the other repositories in this portfolio, read on 2026-12-11: Claude rows are
Anthropic's list prices (platform.claude.com/docs/en/about-claude/pricing) times the 1.10 premium for
the multi-region ``us.`` inference profiles, because the Claude rows of the Bedrock pricing page did not
render; Qwen and Nova rows are Bedrock on-demand prices from aws.amazon.com/bedrock/pricing.
"""

from __future__ import annotations

from dataclasses import dataclass

PRICES_READ_ON = "2026-12-11"
REGIONAL_PREMIUM = 1.10


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    source: str

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input + output_tokens * self.output) / 1e6


def _claude(inp: float, out: float) -> Price:
    return Price(inp * REGIONAL_PREMIUM, out * REGIONAL_PREMIUM, "anthropic list price x1.10 regional premium")


PRICES: dict[str, Price] = {
    "us.anthropic.claude-haiku-5-5": _claude(0.10, 0.50),
    "us.anthropic.claude-sonnet-5-5": _claude(2.00, 10.00),
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": _claude(1.00, 5.00),
    "qwen.qwen3-235b-a22b-2507-v1:0": Price(0.2266, 0.9064, "bedrock on-demand (Sydney row)"),
    "qwen.qwen3-32b-v1:0": Price(0.1545, 0.6180, "bedrock on-demand (Sydney row)"),
    "us.amazon.nova-lite-v1:0": Price(0.06, 0.24, "bedrock on-demand (us-east-1 row)"),
    "scripted": Price(0.0, 0.0, "test double"),
}

SHORT = {
    "us.anthropic.claude-haiku-5-5": "Claude Haiku 5.5",
    "us.anthropic.claude-sonnet-5-5": "Claude Sonnet 5.5",
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": "Claude Haiku 4.5",
    "qwen.qwen3-235b-a22b-2507-v1:0": "Qwen3-235B-A22B",
    "qwen.qwen3-32b-v1:0": "Qwen3-32B",
    "us.amazon.nova-lite-v1:0": "Amazon Nova Lite",
    "scripted": "scripted",
}


def price_for(model: str) -> Price:
    if model not in PRICES:
        raise KeyError(f"no price recorded for {model}")
    return PRICES[model]


def price_table() -> dict[str, dict[str, float | str]]:
    return {
        m: {"input_per_1m": round(p.input, 4), "output_per_1m": round(p.output, 4), "source": p.source}
        for m, p in PRICES.items()
        if m != "scripted"
    }
