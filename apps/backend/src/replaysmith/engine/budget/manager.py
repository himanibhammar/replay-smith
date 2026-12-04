"""BudgetManager: pre-call authorization (worst-case reservation) and post-call reconciliation."""

import time
import uuid
from typing import Any, Dict, Optional

from pydantic import BaseModel

from replaysmith.engine.budget.config import BudgetConfig, ModelPrice
from replaysmith.engine.budget.ledger import BudgetLedger
from replaysmith.engine.budget.redaction import SecretScrubber, scrub_text

PRICE_UNVERIFIED = "PRICE_UNVERIFIED"
FX_UNVERIFIED = "FX_UNVERIFIED"
UNKNOWN_PURPOSE = "UNKNOWN_PURPOSE"
PROJECT_CAP_EXCEEDED = "PROJECT_CAP_EXCEEDED"
PURPOSE_CAP_EXCEEDED = "PURPOSE_CAP_EXCEEDED"
UNKNOWN_MODEL = "UNKNOWN_MODEL"


class Authorization(BaseModel):
    ok: bool
    request_id: str
    reason: Optional[str] = None
    detail: str = ""
    reserved_inr: float = 0.0
    remaining_inr: float = 0.0


class BudgetManager:
    def __init__(
        self,
        ledger: BudgetLedger,
        config: BudgetConfig,
        scrubber: Optional[SecretScrubber] = None,
        plumbing_only: bool = False,
    ) -> None:
        self.ledger = ledger
        self.config = config
        self.scrubber = scrubber
        self.plumbing_only = plumbing_only

    def _scrub(self, s: str) -> str:
        return self.scrubber.scrub(s) if self.scrubber else scrub_text(s)

    def _usd_to_inr(self, usd: float) -> float:
        return usd * float(self.config.fx.usd_to_inr or 0.0)

    def _cost_usd(self, price: ModelPrice, in_tok: int, out_tok: int, think_tok: int) -> float:
        if price.free:
            return 0.0
        think_price = price.thinking_usd_per_mtok if price.thinking_usd_per_mtok is not None else price.output_usd_per_mtok
        return (
            in_tok * float(price.input_usd_per_mtok) + out_tok * float(price.output_usd_per_mtok) + think_tok * float(think_price)
        ) / 1_000_000.0

    def _entry(self, kind: str, rid: str, corr: str, provider: str, model: str, purpose: str, **kw: Any) -> Dict[str, Any]:
        e: Dict[str, Any] = {
            "ts": time.time(),
            "kind": kind,
            "request_id": self._scrub(rid),
            "correlation_id": self._scrub(corr),
            "provider": self._scrub(provider),
            "model": self._scrub(model),
            "purpose": self._scrub(purpose),
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "cost_usd": 0.0,
            "cost_inr": 0.0,
            "outcome": "",
            "usage_estimated": False,
            "plumbing_only": self.plumbing_only,
        }
        e.update(kw)
        return e

    def remaining_inr(self) -> float:
        st = self.ledger.state()
        return round(self.config.project_cap_inr - st.spent_inr - st.reserved_inr, 6)

    def authorize(
        self,
        *,
        provider: str,
        model: str,
        estimated_input_tokens: int,
        max_output_tokens: int,
        thinking_budget_tokens: int = 0,
        purpose: str = "smoke",
        correlation_id: Optional[str] = None,
        request_id: Optional[str] = None,
        prompt_sha256: str = "",
        allow_purpose_overrun: bool = False,
    ) -> Authorization:
        rid = request_id or uuid.uuid4().hex
        corr = correlation_id or rid

        def deny(reason: str, detail: str, remaining: float = 0.0) -> Authorization:
            with self.ledger.transaction() as tx:
                tx.append(self._entry("deny", rid, corr, provider, model, purpose, outcome=f"DENIED_{reason}",
                                      prompt_sha256=prompt_sha256, note=self._scrub(detail)))
            return Authorization(ok=False, request_id=rid, reason=reason, detail=detail, remaining_inr=remaining)

        price = self.config.price_for(model)
        if price is None:
            return deny(UNKNOWN_MODEL, f"No pricing entry for model '{model}'.")
        if not price.is_usable():
            return deny(PRICE_UNVERIFIED, f"Pricing for model '{model}' is UNVERIFIED; paid calls are refused.")
        if not price.free and not self.config.fx.is_usable():
            return deny(FX_UNVERIFIED, "USD->INR rate is UNVERIFIED; paid calls are refused.")
        if purpose not in self.config.allocations_inr:
            return deny(UNKNOWN_PURPOSE, f"Unknown purpose tag '{purpose}'.")

        reserve_usd = self._cost_usd(price, int(estimated_input_tokens), int(max_output_tokens), int(thinking_budget_tokens))
        reserve_inr = round(0.0 if price.free else self._usd_to_inr(reserve_usd), 6)

        with self.ledger.transaction() as tx:
            st = tx.state
            cap = self.config.project_cap_inr
            margin = self.config.safety_margin_fraction * cap
            remaining = round(cap - st.spent_inr - st.reserved_inr, 6)
            if reserve_inr > remaining - margin + 1e-9:
                tx.append(self._entry("deny", rid, corr, provider, model, purpose,
                                      outcome=f"DENIED_{PROJECT_CAP_EXCEEDED}", prompt_sha256=prompt_sha256,
                                      note=f"reserve {reserve_inr} > remaining {remaining} - margin {margin}"))
                return Authorization(ok=False, request_id=rid, reason=PROJECT_CAP_EXCEEDED,
                                     detail=f"Worst-case reserve INR {reserve_inr} exceeds remaining INR {remaining} minus margin INR {margin}.",
                                     reserved_inr=reserve_inr, remaining_inr=remaining)
            alloc = self.config.allocations_inr[purpose]
            used = st.spent_by_purpose.get(purpose, 0.0) + st.reserved_by_purpose.get(purpose, 0.0)
            if used + reserve_inr > alloc + 1e-9 and not allow_purpose_overrun:
                tx.append(self._entry("deny", rid, corr, provider, model, purpose,
                                      outcome=f"DENIED_{PURPOSE_CAP_EXCEEDED}", prompt_sha256=prompt_sha256,
                                      note=f"purpose {purpose}: used {used} + reserve {reserve_inr} > allocation {alloc}"))
                return Authorization(ok=False, request_id=rid, reason=PURPOSE_CAP_EXCEEDED,
                                     detail=f"Soft cap for '{purpose}' (INR {alloc}) would be exceeded.",
                                     reserved_inr=reserve_inr, remaining_inr=remaining)
            tx.append(self._entry("reserve", rid, corr, provider, model, purpose, cost_usd=round(reserve_usd, 8),
                                  cost_inr=reserve_inr, input_tokens=int(estimated_input_tokens),
                                  output_tokens=int(max_output_tokens), thinking_tokens=int(thinking_budget_tokens),
                                  outcome="RESERVED", usage_estimated=True, prompt_sha256=prompt_sha256))
            return Authorization(ok=True, request_id=rid, reserved_inr=reserve_inr, remaining_inr=remaining - reserve_inr)

    def reconcile(
        self,
        request_id: str,
        *,
        input_tokens: int,
        output_tokens: int,
        thinking_tokens: int = 0,
        outcome: str = "OK",
        usage_estimated: bool = False,
        ambiguous_failure: bool = False,
    ) -> Dict[str, Any]:
        """Replace the reservation with actual cost. ``ambiguous_failure`` (e.g. timeout after contacting upstream)
        charges the full reservation when configured, because the provider may still bill the request."""
        with self.ledger.transaction() as tx:
            res = tx.state.open_reservations.get(request_id)
            if res is None:
                raise KeyError(f"No open reservation for request {request_id}")
            entries = {e["request_id"]: e for e in self.ledger.read_entries() if e.get("kind") == "reserve"}
            r = entries[request_id]
            price = self.config.price_for(r["model"])
            assert price is not None
            if ambiguous_failure and self.config.charge_on_ambiguous_failure:
                cost_inr, cost_usd = float(res["inr"]), float(r.get("cost_usd", 0.0))
                usage_estimated = True
            else:
                cost_usd = self._cost_usd(price, int(input_tokens), int(output_tokens), int(thinking_tokens))
                cost_inr = 0.0 if price.free else round(self._usd_to_inr(cost_usd), 6)
            return tx.append(self._entry(
                "reconcile", request_id, r["correlation_id"], r["provider"], r["model"], r["purpose"],
                cost_usd=round(cost_usd, 8), cost_inr=cost_inr, input_tokens=int(input_tokens),
                output_tokens=int(output_tokens), thinking_tokens=int(thinking_tokens), outcome=outcome,
                usage_estimated=usage_estimated, prompt_sha256=r.get("prompt_sha256", ""),
            ))

    def release(self, request_id: str, outcome: str = "NOT_SENT") -> None:
        """Release a reservation for a request that provably never reached the upstream (cost 0)."""
        with self.ledger.transaction() as tx:
            res = tx.state.open_reservations.get(request_id)
            if res is None:
                return
            r = next(e for e in self.ledger.read_entries() if e.get("kind") == "reserve" and e["request_id"] == request_id)
            tx.append(self._entry("release", request_id, r["correlation_id"], r["provider"], r["model"], r["purpose"], outcome=outcome))
