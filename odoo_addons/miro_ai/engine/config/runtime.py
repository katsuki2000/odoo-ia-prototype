"""Configuration entered by the administrator, bound for the duration of a request or a job.

Outside Odoo (scripts, benchmarks) nothing is bound and the values of settings.py (.env) apply.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from .settings import require_inference_server


@dataclass(frozen=True)
class RuntimeConfig:
    inference_host: str = ''
    trace_enabled: bool | None = None

    @classmethod
    def from_settings(cls, settings):
        return cls(inference_host=settings.inference_host or '', trace_enabled=settings.reasoning_trace_enabled)


_current = ContextVar('runtime_config', default=RuntimeConfig())


@contextmanager
def runtime_config(config):
    token = _current.set(config)
    try:
        yield
    finally:
        _current.reset(token)


def inference_url(default):
    """OpenAI-compatible base URL of the administrator's server, else `default`; refuses an empty address."""
    host = _current.get().inference_host
    return require_inference_server(f'{host}/v1' if host else default)


def trace_enabled(default):
    value = _current.get().trace_enabled
    return default if value is None else value
