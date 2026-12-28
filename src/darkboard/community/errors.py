from __future__ import annotations

from enum import StrEnum


class CommunityErrorCode(StrEnum):
    """Closed reason catalogue for community failures."""

    INVALID_DATA = "invalid_data"
    FORBIDDEN_FIELD = "forbidden_field"
    REFERENCE_CONFIG_MISMATCH = "reference_config_mismatch"
    MISSING_REFERENCE_COVERAGE = "missing_reference_coverage"
    NO_COMMUNITY_MATCHES = "no_community_matches"
    UNKNOWN_VERSION = "unknown_version"
    PROTOCOL_MISMATCH = "protocol_mismatch"
    GAME_KIND_MISMATCH = "game_kind_mismatch"
    SUBMISSION_OWNERSHIP = "submission_ownership"
    DISPLAY_NAME_INVALID = "display_name_invalid"
    MODEL_LABEL_INVALID = "model_label_invalid"
    CANDIDATE_INVALID = "candidate_invalid"
    REFERENCE_BINDING = "reference_binding"
    SCHEMA_VERSION = "schema_version"


class CommunityError(ValueError):
    """A Public Reference Pool, Community Submission, or leaderboard problem."""

    def __init__(
        self,
        message: str,
        code: CommunityErrorCode = CommunityErrorCode.INVALID_DATA,
        *,
        subject: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.subject = subject
