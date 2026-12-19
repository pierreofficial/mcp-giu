"""Job failure messages that are safe to store in `jobs.error` and `files.error`."""

MAX_ERROR_LENGTH = 500


class JobError(Exception):
    """A handler failure whose message is safe to store and log.

    The message must not contain file content, credentials or personal data. Any other
    exception is recorded by its type name only.
    """


def safe_error(exc: Exception) -> str:
    if isinstance(exc, JobError):
        return str(exc)[:MAX_ERROR_LENGTH]
    # Other messages can quote file content or paths, so only the type is kept.
    return f"Unexpected error ({type(exc).__name__})"
