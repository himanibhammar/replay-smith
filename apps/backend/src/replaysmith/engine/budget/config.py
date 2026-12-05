"""Budget configuration. All prices and caps live here (data), never in logic."""

import json
from datetime import date
from pathlib import Path
from typing import Dict, Optional

from pydantic import BaseModel, Field


class ModelPrice(BaseModel):
    """USD per 1M tokens for one model. Unusable until status == VERIFIED with source and date."""

    input_usd_per_mtok: Optional[float] = None
    output_usd_per_mtok: Optional[float] = None
    thinking_usd_per_mtok: Optional[float] = None  # falls back to output price when None
    price_source_url: str = ""
    verified_on: Optional[str] = None  # ISO date
    status: str = "UNVERIFIED"  # "UNVERIFIED" | "VERIFIED"
    free: bool = False  # local/mock upstream with zero cost (still metered)
    valid_until: Optional[str] = None  # ISO date: introductory price ends after this day (prices are higher later)

    def is_usable(self, today: Optional[date] = None) -> bool:
        if self.free:
            return True
        if self.valid_until and (today or date.today()) > date.fromisoformat(self.valid_until):
            return False  # stale introductory price: refuse rather than under-account
        return (
            self.status == "VERIFIED"
            and bool(self.verified_on)
            and bool(self.price_source_url)
            and self.input_usd_per_mtok is not None
            and self.output_usd_per_mtok is not None
        )


class FxRate(BaseModel):
    usd_to_inr: Optional[float] = None
    source_url: str = ""
    verified_on: Optional[str] = None
    status: str = "UNVERIFIED"

    def is_usable(self) -> bool:
        return self.status == "VERIFIED" and bool(self.verified_on) and self.usd_to_inr is not None and self.usd_to_inr > 0


class BudgetConfig(BaseModel):
    project_cap_inr: float = 200.0
    safety_margin_fraction: float = Field(default=0.10, ge=0.0, lt=1.0)  # fraction of the project cap held back
    allocations_inr: Dict[str, float] = Field(
        default_factory=lambda: {
            "smoke": 10.0,
            "initial_repair": 30.0,
            "iterative": 60.0,
            "final_demo": 50.0,
            "reserve": 50.0,
        }
    )
    prices: Dict[str, ModelPrice] = Field(default_factory=dict)
    fx: FxRate = Field(default_factory=FxRate)
    charge_on_ambiguous_failure: bool = True  # timeouts/5xx after contacting upstream are charged at the reservation

    @classmethod
    def load(cls, path: Path) -> "BudgetConfig":
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))

    def price_for(self, model: str) -> Optional[ModelPrice]:
        return self.prices.get(model)


GEMINI_MODEL = "gemini-3.8-flash"


def gemini_budget_config() -> BudgetConfig:
    """Default config plus the ONE verified Gemini price entry (Prompt 28; sources and dates in docs/research/PROMPT28_GEMINI_API_SETUP.md).

    Introductory Standard-tier price, valid through 2026-12-31; from 2027-01-01 Google lists input $1.50 / output $7.50, so the
    entry becomes unusable after that day until re-verified. Output price includes thinking tokens (no separate thinking price).
    Every other model stays UNVERIFIED and is refused.
    """
    cfg = default_budget_config()
    cfg.prices[GEMINI_MODEL] = ModelPrice(
        input_usd_per_mtok=0.75, output_usd_per_mtok=3.75, thinking_usd_per_mtok=None,
        price_source_url="https://aistudio.google.com/docs/pricing", verified_on="2026-12-05",
        status="VERIFIED", valid_until="2026-12-31")
    cfg.fx = FxRate(usd_to_inr=93.0431, source_url="https://www.rbi.org.in/ (FBIL reference rate, as at 1.00pm Dec 04, 2026)",
                    verified_on="2026-12-04", status="VERIFIED")
    return cfg


def default_budget_config() -> BudgetConfig:
    """Shipped default: cap INR 200, NO usable prices (a placeholder entry is explicitly UNVERIFIED)."""
    return BudgetConfig(
        prices={"gemini-PLACEHOLDER": ModelPrice(price_source_url="", verified_on=None, status="UNVERIFIED")},
        fx=FxRate(status="UNVERIFIED"),
    )
