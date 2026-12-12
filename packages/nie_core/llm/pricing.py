"""Model prices in USD per 1M tokens (input, output).

DeepSeek prices were checked against https://api-docs.deepseek.com/quick_start/pricing/ on
2026-12-06. They are the peak-hour, cache-miss rates, which is a conservative upper bound:
off-peak hours cost half and cache hits are far cheaper, and neither discount is assumed.
NIE_LLM_PRICE_IN / NIE_LLM_PRICE_OUT give the price of a model that is not in the table below;
they never replace the price of a listed model (the judge costs about 4x the writer, so one
override for every model would understate real spend). Edit the table when a price changes.
"""

from __future__ import annotations

from nie_core.config import Settings
from nie_core.llm.types import LlmFatalError

DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    "deepseek-flash": (0.30, 1.20),
    # Legacy name: the provider serves it with the flash model and bills the flash price.
    "deepseek-v4-flash": (0.30, 1.20),
    "deepseek-v4-pro": (1.32, 3.96),
}


DRY_RUN_PREFIX = "dry-run:"


def price_for(model: str, settings: Settings) -> tuple[float, float]:
    if model.startswith(DRY_RUN_PREFIX):
        return 0.0, 0.0
    if model in DEFAULT_PRICES:
        return DEFAULT_PRICES[model]
    if settings.llm_price_in is not None and settings.llm_price_out is not None:
        return settings.llm_price_in, settings.llm_price_out
    if model.startswith("mock"):
        return 1.0, 1.0
    raise LlmFatalError(
        f"Chưa biết giá của model '{model}'. Đặt NIE_LLM_PRICE_IN và NIE_LLM_PRICE_OUT (USD/1M token)."
    )


def cost_usd(tokens_in: int, tokens_out: int, price: tuple[float, float]) -> float:
    return (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000
