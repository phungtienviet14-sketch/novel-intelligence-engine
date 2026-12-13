"""Model prices in USD per 1M tokens (input, output).

DeepSeek prices were checked against https://api-docs.deepseek.com/quick_start/pricing/ on
2026-12-06. They are the peak-hour, cache-miss rates, which is a conservative upper bound:
off-peak hours cost half and cache hits are far cheaper, and neither discount is assumed.
NIE_LLM_PRICE_IN / NIE_LLM_PRICE_OUT give the price of a model that is not in the table below;
they never replace the price of a listed model (the judge costs about 4x the writer, so one
override for every model would understate real spend). Edit the table when a price changes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from nie_core.config import Settings
from nie_core.llm.types import LlmFatalError

DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    "deepseek-flash": (0.30, 1.20),
    # Legacy name: the provider serves it with the flash model and bills the flash price.
    "deepseek-v4-flash": (0.30, 1.20),
    "deepseek-v4-pro": (1.32, 3.96),
}


# Cache-hit input price at peak (USD per 1M tokens), same source and date as above. A model listed
# here is billed by DeepSeek's rules: cache hits at this price, and half price off-peak.
CACHE_HIT_PRICES: dict[str, float] = {
    "deepseek-flash": 0.006,
    "deepseek-v4-flash": 0.006,
    "deepseek-v4-pro": 0.044,
}
OFFPEAK_FACTOR = 0.5
# A call this close to a window edge is billed at peak: the provider's clock and ours may differ.
EDGE_MARGIN = timedelta(minutes=3)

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


def peak_windows(spec: str) -> list[tuple[int, int]]:
    """ "01-04,06-10" -> [(1, 4), (6, 10)]: UTC hours, start inclusive, end exclusive."""
    out: list[tuple[int, int]] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        start, _, end = part.partition("-")
        a, b = int(start), int(end)
        if not (0 <= a < b <= 24):
            raise ValueError(f"khung giờ không hợp lệ: {part}")
        out.append((a, b))
    return out


def is_peak(at: datetime, spec: str) -> bool:
    """Peak hours are Monday to Friday, UTC. Near an edge counts as peak (the dearer guess).

    Chinese public holidays are off-peak at the provider but not known here: billed as peak,
    which overstates the cost, never understates it.
    """
    at = at.astimezone(UTC)
    for moment in (at - EDGE_MARGIN, at, at + EDGE_MARGIN):
        if moment.weekday() >= 5:
            continue
        hour = moment.hour
        if any(a <= hour < b for a, b in peak_windows(spec)):
            return True
    return False


def actual_cost(
    model: str,
    tokens_in: int,
    tokens_out: int,
    cached: int,
    settings: Settings,
    at: datetime | None = None,
) -> float:
    """What a finished call cost. Listed DeepSeek models get the cache-hit price for cached input
    and, when NIE_LLM_OFFPEAK_PRICING is on, the off-peak discount; every other model is billed
    as :func:`cost_usd` (no discount assumed)."""
    price = price_for(model, settings)
    hit = CACHE_HIT_PRICES.get(model)
    if hit is None or not settings.llm_offpeak_pricing:
        return cost_usd(tokens_in, tokens_out, price)
    cached = min(max(cached, 0), tokens_in)
    usd = ((tokens_in - cached) * price[0] + cached * hit + tokens_out * price[1]) / 1_000_000
    if not is_peak(at or datetime.now(UTC), settings.llm_peak_hours_utc):
        usd *= OFFPEAK_FACTOR
    return usd
