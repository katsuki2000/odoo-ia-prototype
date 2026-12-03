"""Configuration entered by the administrator, bound for the duration of a request or a job.

Outside Odoo (scripts, benchmarks) nothing is bound and the values of settings.py (.env) apply.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from .settings import require_inference_server


@dataclass(frozen=True)
class RuntimeConfig:
    inference_host: str = ''
    llm_base_url: str = ''
    llm_model: str = ''
    llm_api_key: str = field(default='', repr=False)
    send_reasoning_effort: bool = True
    trace_enabled: bool | None = None

    @classmethod
    def from_settings(cls, settings):
        return cls(
            inference_host=settings.inference_host or '',
            llm_base_url=settings.llm_base_url or '',
            llm_model=settings.llm_model or '',
            llm_api_key=settings._llm_api_key() or '',
            send_reasoning_effort=settings.send_reasoning_effort,
            trace_enabled=settings.reasoning_trace_enabled,
        )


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


def llm_url(default):
    """Base URL of the OpenAI-compatible endpoint answering the questions: the administrator's LLM endpoint, else the inference server."""
    return _current.get().llm_base_url or inference_url(default)


def llm_model(default):
    return _current.get().llm_model or default


def llm_key(default):
    return _current.get().llm_api_key or default


def reasoning_effort(value):
    """`value`, or None when the administrator's endpoint refuses a reasoning level."""
    return value if _current.get().send_reasoning_effort else None


def trace_enabled(default):
    value = _current.get().trace_enabled
    return default if value is None else value
