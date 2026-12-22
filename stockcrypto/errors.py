"""Shared domain and provider exceptions."""


class NetworkError(RuntimeError):
    """A market-data provider request failed."""


class UnknownAsset(LookupError):
    """An asset could not be resolved by the available providers."""


class RateLimited(NetworkError):
    """A provider rejected a request because of rate limiting."""
