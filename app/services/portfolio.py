"""Portfolio allocator — tournament-ranked, fixed-weight, liquidity-tiered.

Implements the capital allocation policy from §6 of the plan:
1. Eligibility = live entry condition (TPI==1 AND BTC_TPI==1) + risk gates
2. Rank eligibles by tournament standings score (wins - losses)
3. Take top K, allocate by fixed weights computed at fill time
4. Slot discipline: once filled, position runs until its own TPI==-1
5. Liquidity tiering: per-name cap = min(weight*equity, liquidity_cap)
6. Partial-fill: if fewer than K pass gates, unallocated weight stays as cash
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

from ..config import MintEntry, get_settings
from ..core.signals import TargetState

logger = logging.getLogger("portfolio")


@dataclass
class Allocation:
    symbol: str
    mint: str
    target_usd: float
    weight_pct: float
    rank: int
    liquidity_capped: bool


class PortfolioAllocator:
    def __init__(self) -> None:
        self.s = get_settings()

    def allocate(
        self,
        target_states: Dict[str, TargetState],
        tournament_scores: Dict[str, int],
        equity_usd: float,
        open_positions: List[str],
        liquidity_caps: Dict[str, float],
    ) -> List[Allocation]:
        """Compute target allocations for the current bar.

        - target_states: per-symbol TargetState from the signal engine
        - tournament_scores: per-symbol score (wins - losses)
        - equity_usd: current total equity
        - open_positions: symbols currently held (these are NOT reallocated)
        - liquidity_caps: per-symbol max USD from liquidity guards

        Returns a list of Allocation objects for symbols that need a NEW entry.
        Exits (TPI==-1) are handled separately by the engine.
        """
        s = self.s
        weights = s.effective_rank_weights
        k = s.effective_max_positions

        # Eligible = entry condition met + not already held
        eligible = [
            sym for sym, ts in target_states.items()
            if ts.entry_condition and sym not in open_positions
        ]

        if not eligible:
            return []

        # Rank by tournament score (descending)
        eligible.sort(key=lambda sym: tournament_scores.get(sym, 0), reverse=True)

        # Take top K minus currently open positions
        available_slots = k - len(open_positions)
        if available_slots <= 0:
            return []

        ranked = eligible[:available_slots]
        allocations: List[Allocation] = []

        for rank, symbol in enumerate(ranked):
            if rank >= len(weights):
                break
            weight_pct = weights[rank]
            target_usd = equity_usd * weight_pct / 100.0

            # Liquidity cap
            liq_cap = liquidity_caps.get(symbol, float("inf"))
            liq_capped = target_usd > liq_cap
            final_usd = min(target_usd, liq_cap)

            if final_usd < s.min_order_usd:
                logger.info(
                    "skipping %s: final allocation $%.2f < min order $%.2f",
                    symbol, final_usd, s.min_order_usd,
                )
                continue

            mint_entry = s.get_mint_by_symbol(symbol)
            if mint_entry is None:
                continue

            allocations.append(Allocation(
                symbol=symbol,
                mint=mint_entry.mint,
                target_usd=final_usd,
                weight_pct=weight_pct,
                rank=rank,
                liquidity_capped=liq_capped,
            ))

        return allocations

    def compute_exits(
        self,
        target_states: Dict[str, TargetState],
        open_positions: List[str],
    ) -> List[str]:
        """Determine which open positions should be closed.

        Exit condition: symbol TPI == -1 (BTC gate does NOT apply to exits).
        """
        exits = []
        for symbol in open_positions:
            ts = target_states.get(symbol)
            if ts is not None and ts.exit_condition:
                exits.append(symbol)
        return exits
