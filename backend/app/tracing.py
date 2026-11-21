"""SDK-native spans exported exclusively to Langfuse through OpenInference.

The app owns opt-in, safe identities and the durable UI event. SDKs own span
creation, OpenTelemetry conversion, batching and delivery. Initialization is
process-wide and happens before any runtime worker starts.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from agents import set_trace_processors, trace
from agents.tracing import TracingProcessor
from agents.tracing.span_data import ResponseSpanData
from agents.tracing.traces import NoOpTrace
from langfuse import Langfuse, propagate_attributes
from openinference.instrumentation import TraceConfig
from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor
from opentelemetry import trace as otel_trace
from opentelemetry.sdk.trace import TracerProvider

if TYPE_CHECKING:
    from .config import Settings
    from .runtime import RuntimeConfig

logger = logging.getLogger(__name__)


class ResponseUsageProcessor(TracingProcessor):
    """Bridge OI 2.8.6's omission of SDK redacted ResponseSpanData.usage.

    Runs before OpenInference's on_span_end, while its OTel model span is still
    current and recording. Only numeric public SDK usage fields are copied.
    No model or tool content is recovered when sensitive capture is disabled.
    """

    def on_trace_start(self, trace):
        pass

    def on_trace_end(self, trace):
        pass

    def on_span_start(self, span):
        pass

    def on_span_end(self, span):
        data = span.span_data
        if not isinstance(data, ResponseSpanData) or not isinstance(data.usage, dict):
            return
        current = otel_trace.get_current_span()
        fields = {
            "input_tokens": "llm.token_count.prompt",
            "output_tokens": "llm.token_count.completion",
            "total_tokens": "llm.token_count.total",
        }
        for source, target in fields.items():
            value = data.usage.get(source)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                current.set_attribute(target, value)
        for source, name, target in (
            ("input_tokens_details", "cached_tokens", "llm.token_count.prompt_details.cache_read"),
            ("input_tokens_details", "cache_write_tokens", "llm.token_count.prompt_details.cache_write"),
            ("output_tokens_details", "reasoning_tokens", "llm.token_count.completion_details.reasoning"),
        ):
            details = data.usage.get(source)
            value = details.get(name) if isinstance(details, dict) else None
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                current.set_attribute(target, value)

    def force_flush(self):
        pass  # Langfuse/OpenTelemetry owns batching, never flush at run boundaries.

    def shutdown(self):
        pass


@dataclass
class TracingBackend:
    client: Langfuse
    provider: TracerProvider
    instrumentor: OpenAIAgentsInstrumentor
    public_key: str


_backend: TracingBackend | None = None


def _enabled(config: Settings | RuntimeConfig) -> bool:
    return (
        config.tracing_enabled
        and os.getenv("OPENAI_AGENTS_DISABLE_TRACING", "").lower() not in {"true", "1"}
        and os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() != "false"
        and os.getenv("OTEL_SDK_DISABLED", "false").lower() != "true"
    )


def _safe_base_url(raw: str) -> str | None:
    try:
        parsed = urlsplit(raw)
        if (parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username
                and not parsed.password and not parsed.query and not parsed.fragment):
            return raw.rstrip("/")
    except ValueError:
        pass
    return None


def tracing_status(config: Settings | RuntimeConfig) -> str:
    if not _enabled(config):
        return "disabled"
    if not config.langfuse_public_key or not config.langfuse_secret_key:
        return "missing_key"
    if _backend is None or _backend.public_key != config.langfuse_public_key:
        return "unavailable"
    return "enabled"


def configure_tracing(config: Settings | RuntimeConfig, *, span_exporter=None) -> TracingBackend | None:
    """Initialize once during app startup; never contact the server to make a link.

    ``span_exporter`` permits protocol tests to use OTel's in-memory exporter.
    Production uses Langfuse's asynchronous OTLP exporter and bounded HTTP calls.
    No default OpenAI exporter remains, even when tracing is disabled/misconfigured.
    """
    global _backend
    if _backend is not None:
        raise RuntimeError("Tracing is already configured for this process")
    set_trace_processors([])
    if not _enabled(config) or not config.langfuse_public_key or not config.langfuse_secret_key:
        return None
    base_url = _safe_base_url(config.langfuse_base_url)
    if not base_url:
        logger.warning("Langfuse tracing unavailable: invalid server URL")
        return None
    provider = TracerProvider()
    instrumentor = OpenAIAgentsInstrumentor()
    try:
        client = Langfuse(
            public_key=config.langfuse_public_key,
            secret_key=config.langfuse_secret_key,
            base_url=base_url,
            environment=config.langfuse_environment,
            timeout=5,
            flush_interval=2,
            tracer_provider=provider,
            span_exporter=span_exporter,
        )
        # App opt-in is authoritative over OpenInference's ambient environment.
        hide = not config.tracing_include_sensitive_data
        privacy = TraceConfig(
            hide_inputs=hide, hide_outputs=hide, hide_llm_invocation_parameters=hide,
            # Keep the complete JSON input/output once. Expanding each historical
            # message/tool into attributes exhausts OTel's 128-attribute budget
            # and evicts identity, usage and even the complete content itself.
            hide_llm_tools=True, hide_input_messages=True, hide_output_messages=True,
        )
        set_trace_processors([ResponseUsageProcessor()])
        instrumentor.instrument(tracer_provider=provider, config=privacy, exclusive_processor=False)
        _backend = TracingBackend(client, provider, instrumentor, config.langfuse_public_key)
        return _backend
    except Exception:  # noqa: BLE001 - telemetry must fail open without logging provider secrets.
        # Provider exceptions may contain headers/URLs; never log their payload.
        logger.warning("Langfuse tracing unavailable: initialization failed")
        instrumentor.uninstrument()
        set_trace_processors([])
        provider.shutdown()
        return None


async def shutdown_tracing(backend: TracingBackend | None) -> None:
    """Drain only at process shutdown, after active workers have been joined."""
    global _backend
    if backend is None:
        return
    backend.instrumentor.uninstrument()
    set_trace_processors([])
    _backend = None

    def close():
        try:
            backend.client.shutdown()
        finally:
            backend.provider.shutdown()

    # Export must not block the API event loop or any per-run completion/cancel.
    await asyncio.to_thread(close)


@dataclass
class RunTrace:
    status: str
    trace_id: str | None
    workflow_name: str
    group_id: str
    metadata: dict[str, str]
    sensitive_data: bool = False
    url: str | None = None

    def event(self) -> dict:
        return {
            "provider": "langfuse", "status": self.status, "trace_id": self.trace_id,
            "url": self.url, "workflow_name": self.workflow_name,
            "sensitive_data": self.sensitive_data,
        }

    def run_config(self) -> dict:
        return {
            "tracing_disabled": self.status != "enabled",
            "trace_include_sensitive_data": self.sensitive_data,
            "workflow_name": self.workflow_name,
            "trace_id": f"trace_{self.trace_id}" if self.trace_id else None,
            "group_id": self.group_id,
            "trace_metadata": self.metadata,
        }


@contextmanager
def run_trace(config: RuntimeConfig):
    """One outer trace spans model turns, tools, approvals and child runners."""
    status = tracing_status(config)
    identity = (
        hashlib.sha256(f"famsun:run:{config.run_id}".encode()).hexdigest()[:32]
        if config.run_id else Langfuse.create_trace_id()
    ) if status == "enabled" else None
    base_url = _safe_base_url(config.langfuse_public_base_url or config.langfuse_base_url)
    project = config.langfuse_project_id
    policy = RunTrace(
        status=status, trace_id=identity,
        workflow_name=config.tracing_workflow_name.strip() or "FAMSUN conversation",
        group_id=config.session_id,
        metadata={"run_id": config.run_id, "session_id": config.session_id, "user_id": config.user_id},
        sensitive_data=config.tracing_include_sensitive_data,
        url=(f"{base_url}/project/{project}/traces/{identity}"
             if identity and base_url and re.fullmatch(r"[a-zA-Z0-9_-]+", project) else None),
    )
    native = trace(
        policy.workflow_name,
        trace_id=f"trace_{identity}" if identity else None,
        group_id=policy.group_id, metadata=policy.metadata,
        disabled=status != "enabled",
    )
    if status == "enabled" and isinstance(native, NoOpTrace):
        policy.status, policy.trace_id, policy.url = "disabled", None, None
    backend = _backend
    if policy.status != "enabled" or backend is None:
        with native:
            yield policy
        return
    # Context is entered in the runtime worker, so SDK/OTel ContextVars follow the
    # same async lifetime, including approval waits and delegated model runs.
    failure = None
    with propagate_attributes(
        user_id=config.user_id, session_id=config.session_id,
        metadata={"run_id": config.run_id}, trace_name=policy.workflow_name,
        environment=config.langfuse_environment,
    ), backend.client.start_as_current_observation(
        name=policy.workflow_name, as_type="chain", trace_context={"trace_id": identity},
    ) as observation:
        try:
            with native:
                yield policy
        except BaseException as exc:  # noqa: BLE001 - sanitize telemetry, then re-raise unchanged.
            # Do not let a provider exception's raw text become root-span content.
            observation.update(level="ERROR", status_message="Run ended before completion")
            failure = exc
    if failure is not None:
        raise failure.with_traceback(failure.__traceback__)
