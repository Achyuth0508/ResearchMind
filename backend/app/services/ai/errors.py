class AIError(Exception):
    """Base error for AI providers; messages are user-safe (never contain keys or raw responses)."""

    status_code = 502


class AINotConfiguredError(AIError):
    status_code = 503

    def __init__(self) -> None:
        super().__init__(
            "AI features are not configured. Add GEMINI_API_KEY to the backend .env file and restart the API."
        )


class AITimeoutError(AIError):
    status_code = 504

    def __init__(self) -> None:
        super().__init__("The AI provider took too long to respond. Please try again.")


class AIQuotaError(AIError):
    """Free-tier (or project) quota/rate limit reached. Never retried with a paid fallback."""

    status_code = 429

    def __init__(self) -> None:
        super().__init__(
            "The Gemini API quota or rate limit was reached (free-tier limits apply per project). "
            "Please wait and try again later."
        )


class AIModelUnavailableError(AIError):
    status_code = 502


class AIProviderError(AIError):
    status_code = 502
