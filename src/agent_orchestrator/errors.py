from __future__ import annotations


class OrchestratorError(RuntimeError):
    """Base error for orchestration domain operations."""


class ValidationError(OrchestratorError):
    """Input payload or state transition is invalid."""


class NotFoundError(OrchestratorError):
    """Requested object does not exist."""


class ConflictError(OrchestratorError):
    """Current state prevents requested operation."""


class AuthorizationError(OrchestratorError):
    """Agent is not authorized to perform operation."""
