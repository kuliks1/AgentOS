from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

class EffectClass(str, Enum):
    R0 = "R0"; R1 = "R1"; R2 = "R2"; R3 = "R3"; R4 = "R4"

@dataclass
class Effect:
    effect_id: str
    effect_class: EffectClass
    forward: Callable[[], None]
    inverse_or_compensate: Callable[[], None] | None = None
    applied: bool = False

@dataclass
class EffectJournal:
    entries: list[Effect] = field(default_factory=list)

    def apply(self, effect: Effect) -> None:
        effect.forward()
        effect.applied = True
        self.entries.append(effect)

    def recover_local(self) -> None:
        for effect in reversed(self.entries):
            if effect.applied and effect.effect_class == EffectClass.R1:
                if effect.inverse_or_compensate is None:
                    raise RuntimeError(f"Missing inverse for {effect.effect_id}")
                effect.inverse_or_compensate()
                effect.applied = False
