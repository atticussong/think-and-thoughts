"""Post-GUI ephemeral 2-line action signature card (Anti-Chat transient HUD)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from echointent.decoder.viseme_lattice import DecodedResult


@dataclass
class TransientActionCard:
    """Ephemeral 2-line confirmation pill designed for cursor overlay or monochrome waveguide HUD.

    Zero conversational filler: displays only the parsed structured action, wheel-selectable
    parameter candidates, verification badge, and self-destructs upon commit or abort.
    """

    action_type: str
    summary_text: str
    target_symbol: str = ""
    param_options: tuple[str, ...] = field(default_factory=tuple)
    selected_index: int = 0
    needs_verification: bool = False
    physical_log_prob: float = 0.0
    committed: bool = False
    dismissed: bool = False

    @classmethod
    def from_decoded(cls, result: DecodedResult) -> TransientActionCard:
        cand = result.candidate
        return cls(
            action_type=cand.action_type,
            summary_text=cand.text,
            target_symbol=cand.target_symbol,
            param_options=cand.param_candidates,
            selected_index=0,
            needs_verification=result.needs_verification,
            physical_log_prob=result.physical_log_prob,
        )

    @property
    def active_param(self) -> str:
        if not self.param_options:
            return ""
        return self.param_options[self.selected_index]

    def cycle_param(self, step: int = 1) -> str:
        """Scroll parameter candidate via mouse wheel or finger ring micro-slide."""
        if not self.param_options or self.dismissed:
            return ""
        self.selected_index = (self.selected_index + step) % len(self.param_options)
        return self.active_param

    def commit(self, executor: Callable[[TransientActionCard], str] | None = None) -> str:
        """Execute bound harness action and immediately destroy the transient card."""
        if self.dismissed:
            raise RuntimeError("TransientActionCard has already been destroyed.")
        self.committed = True
        self.dismissed = True
        if executor is not None:
            return executor(self)
        param_note = f" [{self.active_param}]" if self.active_param else ""
        return f"EXECUTED({self.action_type}): {self.summary_text}{param_note}"

    def abort(self) -> None:
        """Cancel and immediately destroy the transient card."""
        self.committed = False
        self.dismissed = True

    def render_hud_lines(self) -> tuple[str, str]:
        """Render minimalist 2-line monochrome HUD representation."""
        if self.dismissed:
            return ("", "")
        badge = "[需核对]" if self.needs_verification else "[⚡就绪]"
        target = f" ({self.target_symbol})" if self.target_symbol else ""
        line1 = f"{badge} {self.action_type.upper()}{target}: {self.summary_text}"

        if self.param_options:
            pills = " ".join(
                f"▶[{opt}]" if idx == self.selected_index else f" {opt} "
                for idx, opt in enumerate(self.param_options)
            )
            line2 = f"参数滚轮: {pills}  | [↵ 拍板即焚 / Esc 取消]"
        else:
            line2 = "[↵ 拍板执行即刻销毁  |  Esc 取消]"
        return (line1, line2)
