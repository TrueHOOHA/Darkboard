from __future__ import annotations

from enum import StrEnum


class BenchmarkErrorCode(StrEnum):
    """Closed reason catalogue for benchmark failures."""

    INVALID_DATA = "invalid_data"
    FORBIDDEN_FIELD = "forbidden_field"
    REFERENCE_CONFIG_MISMATCH = "reference_config_mismatch"
    MISSING_REFERENCE_COVERAGE = "missing_reference_coverage"
    NO_BENCHMARK_GAMES = "no_benchmark_games"
    UNKNOWN_VERSION = "unknown_version"
    ARCHIVED_VERSION = "archived_version"
    UNREPRODUCIBLE_REFERENCE = "unreproducible_reference"
    PROTOCOL_MISMATCH = "protocol_mismatch"
    GAME_KIND_MISMATCH = "game_kind_mismatch"
    DISPLAY_NAME_INVALID = "display_name_invalid"
    MODEL_LABEL_INVALID = "model_label_invalid"
    CANDIDATE_INVALID = "candidate_invalid"
    REFERENCE_BINDING = "reference_binding"
    SCHEMA_VERSION = "schema_version"


class BenchmarkError(ValueError):
    """A Public Reference Pool, Benchmark Result, or leaderboard problem."""

    def __init__(
        self,
        message: str,
        code: BenchmarkErrorCode = BenchmarkErrorCode.INVALID_DATA,
        *,
        subject: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.subject = subject
