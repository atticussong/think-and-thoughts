"""Unit tests for viseme clustering, context disambiguation, anti-hallucination veto, and transient HUD cards."""

from __future__ import annotations

import pytest

from echointent.context.snapshot import WorkspaceContext
from echointent.decoder.viseme_lattice import (
    CandidateIntent,
    ContextConditionedLatticeDecoder,
    romanize_to_visemes,
    synthesize_viseme_lattice,
)
from echointent.hud.action_card import TransientActionCard


def test_homophenous_mandarin_syllables_share_viseme_clusters() -> None:
    """Bilabials (b/p/m) and alveolars (d/t/n/l) must map to identical silent viseme skeletons."""
    v1 = romanize_to_visemes("ba dai gai")
    v2 = romanize_to_visemes("pa tai kai")
    v3 = romanize_to_visemes("ma nai hai")
    assert v1 == v2 == v3


def test_context_prior_resolves_homophenous_ambiguity() -> None:
    """When two commands have indistinguishable mouth kinematics, active IDE symbols disambiguate."""
    ctx = WorkspaceContext(
        platform_name="windows",
        app_name="VS Code",
        window_title="network.py - VS Code",
        focused_text="retry_limit = 3",
        symbols=("retry_limit",),
        clipboard_preview="5",
    )

    target = CandidateIntent(
        text="把 retry_limit 改成 5",
        romanized="ba dai gai wu",
        action_type="ide.edit",
        target_symbol="retry_limit",
        param_candidates=("5", "3"),
    )
    homophone_distractor = CandidateIntent(
        text="把大麦买五斤",
        romanized="pa tai kai wu",
        action_type="shopping.add",
    )

    # Identical viseme sequences -> physical likelihoods are tied without context
    assert target.visemes == homophone_distractor.visemes
    lattice = synthesize_viseme_lattice(target.visemes, seed=3)

    decoder = ContextConditionedLatticeDecoder()
    empty_ranked = decoder.decode(lattice, [homophone_distractor, target], WorkspaceContext())
    assert abs(empty_ranked[0].physical_log_prob - empty_ranked[1].physical_log_prob) < 1e-9

    ctx_ranked = decoder.decode(lattice, [homophone_distractor, target], ctx)
    assert ctx_ranked[0].candidate.text == "把 retry_limit 改成 5"
    assert ctx_ranked[0].context_bonus > 0.2
    assert not ctx_ranked[0].context_vetoed


def test_anti_hallucination_physical_veto_blocks_screen_hijack() -> None:
    """Out-of-context mouthing ('晚上八点拿快递') must NOT be hijacked by strong IDE screen context."""
    strong_ide_ctx = WorkspaceContext(
        platform_name="windows",
        app_name="VS Code",
        window_title="database.py - VS Code",
        focused_text="delete_table(timeout_ms=5000)",
        symbols=("delete_table", "timeout_ms"),
        clipboard_preview="5000",
    )

    screen_trap = CandidateIntent(
        text="执行 delete_table 5000",
        romanized="ba timeout_ms gai 5000",
        action_type="ide.exec",
        target_symbol="delete_table",
        param_candidates=("5000",),
    )
    actual_spoken = CandidateIntent(
        text="晚上八点拿快递",
        romanized="wan shang ba dian na kuai di",
        action_type="reminder.add",
        param_candidates=("20:00",),
    )

    lattice = synthesize_viseme_lattice(actual_spoken.visemes, seed=21)
    decoder = ContextConditionedLatticeDecoder()
    ranked = decoder.decode(lattice, [screen_trap, actual_spoken], strong_ide_ctx)

    assert ranked[0].candidate.text == "晚上八点拿快递"
    trap_result = next(r for r in ranked if r.candidate.text == "执行 delete_table 5000")
    assert trap_result.context_vetoed is True
    assert trap_result.context_bonus == 0.0


def test_transient_action_card_wheel_cycle_and_self_destruct() -> None:
    """Verify Post-GUI card cycles parameters cleanly and self-destructs upon commit."""
    cand = CandidateIntent(
        text="把 timeout_ms 改成 5000",
        romanized="ba timeout gai 5000",
        action_type="ide.edit",
        target_symbol="timeout_ms",
        param_candidates=("5000", "3000", "1000"),
    )
    lattice = synthesize_viseme_lattice(cand.visemes, seed=5)
    res = ContextConditionedLatticeDecoder().decode(lattice, [cand], WorkspaceContext())[0]

    card = TransientActionCard.from_decoded(res)
    line1, line2 = card.render_hud_lines()
    assert "timeout_ms" in line1
    assert "▶[5000]" in line2

    assert card.cycle_param(1) == "3000"
    outcome = card.commit()
    assert "3000" in outcome
    assert card.committed is True
    assert card.dismissed is True
    assert card.render_hud_lines() == ("", "")

    with pytest.raises(RuntimeError):
        card.commit()
