"""
Retry Utilities
Provides retry logic with exponential backoff for external API calls.
"""

import time
import functools
from typing import Callable, TypeVar, Any, Optional
from config import get_config

T = TypeVar('T')


class RetryError(Exception):
    """Raised when all retry attempts fail."""

    def __init__(self, message: str, last_exception: Optional[Exception] = None):
        super().__init__(message)
        self.last_exception = last_exception


def retry(
    max_attempts: Optional[int] = None,
    backoff: Optional[float] = None,
    exceptions: tuple = (Exception,),
    on_retry: Optional[Callable[[int, Exception], None]] = None
):
    """
    Decorator that retries a function with exponential backoff.

    Args:
        max_attempts: Maximum number of attempts (default from config)
        backoff: Backoff multiplier (default from config)
        exceptions: Tuple of exception types to catch
        on_retry: Optional callback(attempt, exception) called on each retry

    Usage:
        @retry()
        def fetch_data():
            ...

        @retry(max_attempts=5, exceptions=(requests.RequestException,))
        def call_api():
            ...
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> T:
            config = get_config()
            attempts = max_attempts or config.max_retries
            multiplier = backoff or config.retry_backoff

            last_exception = None

            for attempt in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e

                    if attempt == attempts:
                        # Final attempt failed
                        raise RetryError(
                            f"{func.__name__} failed after {attempts} attempts: {e}",
                            last_exception=e
                        )

                    # Calculate wait time with exponential backoff
                    wait_time = multiplier ** (attempt - 1)

                    if on_retry:
                        on_retry(attempt, e)

                    time.sleep(wait_time)

            # Should never reach here, but just in case
            raise RetryError(f"{func.__name__} failed", last_exception=last_exception)

        return wrapper
    return decorator


def retry_call(
    func: Callable[..., T],
    *args,
    max_attempts: Optional[int] = None,
    backoff: Optional[float] = None,
    exceptions: tuple = (Exception,),
    **kwargs
) -> T:
    """
    Call a function with retry logic (non-decorator version).

    Args:
        func: Function to call
        *args: Positional arguments for func
        max_attempts: Maximum number of attempts
        backoff: Backoff multiplier
        exceptions: Tuple of exception types to catch
        **kwargs: Keyword arguments for func

    Usage:
        result = retry_call(requests.get, url, max_attempts=3)
    """
    config = get_config()
    attempts = max_attempts or config.max_retries
    multiplier = backoff or config.retry_backoff

    last_exception = None

    for attempt in range(1, attempts + 1):
        try:
            return func(*args, **kwargs)
        except exceptions as e:
            last_exception = e

            if attempt == attempts:
                raise RetryError(
                    f"{func.__name__} failed after {attempts} attempts: {e}",
                    last_exception=e
                )

            wait_time = multiplier ** (attempt - 1)
            time.sleep(wait_time)

    raise RetryError(f"{func.__name__} failed", last_exception=last_exception)
