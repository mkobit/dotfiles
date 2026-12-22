"""Names that Python 3.8 does not have."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, TypeVar

if TYPE_CHECKING:
    from typing_extensions import override
else:
    _F = TypeVar("_F", bound=Callable)

    def override(function: _F) -> _F:
        return function


__all__ = ["override"]
