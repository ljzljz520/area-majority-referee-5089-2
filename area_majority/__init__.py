"""区域多数：四区连通手绘岛图上的多数计分小样。"""

from .engine import Engine, RuleError, divergence, normalize_cells, replay_steps, run_ops

__all__ = [
    "Engine",
    "RuleError",
    "divergence",
    "normalize_cells",
    "replay_steps",
    "run_ops",
]
