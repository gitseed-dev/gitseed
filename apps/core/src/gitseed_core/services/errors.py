class ServiceError(Exception):
    """Base class for domain/service layer errors (no FastAPI imports)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class Unauthorized(ServiceError):
    """401: Missing, invalid, or expired credentials."""


class Forbidden(ServiceError):
    """403: Authenticated, but not allowed to perform this action."""


class NotFound(ServiceError):
    """404: Requested entity does not exist."""


class Conflict(ServiceError):
    """409: State or uniqueness conflict."""


class UnapprovedCommit(Conflict):
    """409: The branch to merge isn't at the commit that was approved."""

    def __init__(self, repo_full_name: str, approved: str | None, current: str | None) -> None:
        if not approved:
            detail = f"no approved commit is recorded for {repo_full_name}"
        elif not current:
            detail = f"{repo_full_name} is no longer at the approved commit {approved[:7]}"
        else:
            detail = (
                f"{repo_full_name} was approved at {approved[:7]} but is now at {current[:7]}"
            )
        super().__init__(
            f"Merge stopped: {detail}. Review the latest commits and approve again."
        )


class Invalid(ServiceError):
    """422: Domain rule or input validation failure."""


class RateLimited(ServiceError):
    """429: Too many requests / rate limit exceeded."""


