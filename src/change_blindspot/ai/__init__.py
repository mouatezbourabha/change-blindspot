"""Optional explanations by Claude. The rest of the engine never needs this package."""

from .context import build_context
from .explain import explain

__all__ = ["build_context", "explain"]
