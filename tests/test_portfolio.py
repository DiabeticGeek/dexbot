"""Unit tests for the portfolio allocator.

Tests the capital allocation policy from §6:
- Tournament-ranked selection (top K by score)
- Fixed weights per rank
- Liquidity capping
- Slot discipline (no reallocation of held positions)
- Exit computation (TPI == -1 only, BTC gate not applied)
"""
from __future__ import annotations

import pytest

from app.config import get_settings
from app.core.signals import TargetState
from app.services.portfolio import PortfolioAllocator


@pytest.fixture
def allocator():
    return PortfolioAllocator()


def _make_target_states(symbols_tpi: dict, btc_tpi: float = 1.0) -> dict:
    """Build target states: {symbol: tpi_value}."""
    return {
        sym: TargetState(
            symbol=sym,
            symbol_tpi=tpi,
            btc_tpi=btc_tpi,
            target="long" if (tpi == 1.0 and btc_tpi == 1.0) else "flat",
        )
        for sym, tpi in symbols_tpi.items()
    }


class TestAllocate:
    def test_no_eligible(self, allocator):
        """No allocations when no symbols have entry condition."""
        targets = _make_target_states({"BONK": -1.0, "WIF": 0.0})
        result = allocator.allocate(
            target_states=targets,
            tournament_scores={"BONK": 5, "WIF": 3},
            equity_usd=10_000,
            open_positions=[],
            liquidity_caps={},
        )
        assert result == []

    def test_btc_negative_blocks_entries(self, allocator):
        """No entries when BTC TPI is -1."""
        targets = _make_target_states({"BONK": 1.0}, btc_tpi=-1.0)
        result = allocator.allocate(
            target_states=targets,
            tournament_scores={"BONK": 5},
            equity_usd=10_000,
            open_positions=[],
            liquidity_caps={},
        )
        assert result == []

    def test_ranks_by_tournament_score(self, allocator):
        """Higher tournament score gets higher rank (more allocation)."""
        targets = _make_target_states({"BONK": 1.0, "WIF": 1.0, "JUP": 1.0})
        scores = {"BONK": 10, "WIF": 5, "JUP": -2}
        result = allocator.allocate(
            target_states=targets,
            tournament_scores=scores,
            equity_usd=10_000,
            open_positions=[],
            liquidity_caps={},
        )
        assert len(result) == 3
        assert result[0].symbol == "BONK"  # highest score
        assert result[1].symbol == "WIF"
        assert result[2].symbol == "JUP"

    def test_fixed_weights(self, allocator):
        """Rank 1 gets 25%, rank 2 gets 20%, etc."""
        targets = _make_target_states({"BONK": 1.0, "WIF": 1.0})
        result = allocator.allocate(
            target_states=targets,
            tournament_scores={"BONK": 10, "WIF": 5},
            equity_usd=10_000,
            open_positions=[],
            liquidity_caps={},
        )
        assert result[0].weight_pct == 25.0  # rank 1
        assert result[0].target_usd == 2500.0  # 25% of $10k
        assert result[1].weight_pct == 20.0  # rank 2
        assert result[1].target_usd == 2000.0

    def test_liquidity_cap(self, allocator):
        """Liquidity cap should reduce allocation if below target."""
        targets = _make_target_states({"BONK": 1.0})
        result = allocator.allocate(
            target_states=targets,
            tournament_scores={"BONK": 10},
            equity_usd=10_000,
            open_positions=[],
            liquidity_caps={"BONK": 500.0},  # cap at $500
        )
        assert len(result) == 1
        assert result[0].target_usd == 500.0
        assert result[0].liquidity_capped is True

    def test_skips_held_positions(self, allocator):
        """Already-held positions should not get new allocations."""
        targets = _make_target_states({"BONK": 1.0, "WIF": 1.0})
        result = allocator.allocate(
            target_states=targets,
            tournament_scores={"BONK": 10, "WIF": 5},
            equity_usd=10_000,
            open_positions=["BONK"],  # already held
            liquidity_caps={},
        )
        assert len(result) == 1
        assert result[0].symbol == "WIF"

    def test_respects_max_positions(self, allocator):
        """Should not allocate beyond K slots."""
        s = get_settings()
        k = s.effective_max_positions
        targets = _make_target_states({f"TK{i}": 1.0 for i in range(k + 3)})
        scores = {f"TK{i}": 10 - i for i in range(k + 3)}
        result = allocator.allocate(
            target_states=targets,
            tournament_scores=scores,
            equity_usd=10_000,
            open_positions=[],
            liquidity_caps={},
        )
        assert len(result) <= k

    def test_below_min_order_skipped(self, allocator):
        """Allocation below min order USD should be skipped."""
        targets = _make_target_states({"BONK": 1.0})
        result = allocator.allocate(
            target_states=targets,
            tournament_scores={"BONK": 10},
            equity_usd=100.0,  # very small equity → 25% = $25, at min
            open_positions=[],
            liquidity_caps={"BONK": 10.0},  # cap below min order
        )
        assert result == []  # $10 < min_order $25


class TestComputeExits:
    def test_exit_on_tpi_negative(self, allocator):
        """Should exit when symbol TPI == -1."""
        targets = _make_target_states({"BONK": -1.0, "WIF": 1.0})
        exits = allocator.compute_exits(targets, ["BONK", "WIF"])
        assert "BONK" in exits
        assert "WIF" not in exits

    def test_no_exit_on_btc_negative(self, allocator):
        """Should NOT exit when BTC is -1 but symbol TPI is still +1."""
        targets = _make_target_states({"BONK": 1.0}, btc_tpi=-1.0)
        exits = allocator.compute_exits(targets, ["BONK"])
        assert "BONK" not in exits

    def test_no_exit_on_tpi_zero(self, allocator):
        """Should NOT exit when TPI == 0 (hold)."""
        targets = _make_target_states({"BONK": 0.0})
        exits = allocator.compute_exits(targets, ["BONK"])
        assert "BONK" not in exits

    def test_exit_with_btc_negative_and_symbol_negative(self, allocator):
        """Should exit when symbol TPI == -1 regardless of BTC."""
        targets = _make_target_states({"BONK": -1.0}, btc_tpi=-1.0)
        exits = allocator.compute_exits(targets, ["BONK"])
        assert "BONK" in exits
