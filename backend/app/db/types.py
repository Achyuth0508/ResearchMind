"""Pure-Python pgvector column type (avoids the compiled `pgvector` package)."""
from collections.abc import Sequence

from sqlalchemy.types import UserDefinedType


def to_vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def parse_vector_literal(value: str) -> list[float]:
    inner = value.strip()[1:-1]
    return [float(v) for v in inner.split(",")] if inner else []


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_: object) -> str:
        return f"extensions.vector({self.dimensions})"

    def bind_processor(self, dialect):  # noqa: ANN001, ANN201
        def process(value: Sequence[float] | None) -> str | None:
            if value is None:
                return None
            if len(value) != self.dimensions:
                raise ValueError(f"Expected {self.dimensions} dimensions, got {len(value)}.")
            return to_vector_literal(value)

        return process

    def bind_expression(self, bindvalue):  # noqa: ANN001, ANN201
        from sqlalchemy import cast

        return cast(bindvalue, self)

    def result_processor(self, dialect, coltype):  # noqa: ANN001, ANN201
        def process(value: str | None) -> list[float] | None:
            return None if value is None else parse_vector_literal(value)

        return process
