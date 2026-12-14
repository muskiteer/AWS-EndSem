"""Cognito JWT authentication claim extraction."""

from __future__ import annotations

from typing import Any

from src.common.responses import ApiError


def extract_user_id(event: dict[str, Any]) -> str:
    """Derive userId strictly from verified API Gateway JWT authorizer claims.

    Never reads userId from request bodies, headers, or query parameters.
    """
    authorizer = event.get("requestContext", {}).get("authorizer", {})
    jwt_block = authorizer.get("jwt", {})
    claims = jwt_block.get("claims", {})
    user_id = claims.get("sub") or claims.get("cognito:username")
    if not isinstance(user_id, str) or not user_id.strip():
        raise ApiError(401, "UNAUTHORIZED", "Missing verified user identity in token claims.")
    return user_id.strip()
