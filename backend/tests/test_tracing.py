"""Real Agents/OpenInference/Langfuse spans; fixture Responses, no remote export."""

import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from agents import Agent, OpenAIResponsesModel, RunConfig, Runner, function_tool
from agents.sandbox import Manifest
from agents.sandbox.sandboxes.unix_local import UnixLocalSandboxClient
from agents.tracing import function_span, get_current_trace, response_span
from agents.tracing import setup as tracing_setup
from agents.tracing.provider import DefaultTraceProvider
from app import runtime, tracing
from app.config import Settings
from app.runtime import RuntimeConfig
from openai import AsyncOpenAI
from openai.types.responses import Response
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


def config(**overrides):
    values = {
        "base_url": "https://third-party.test/v1", "api_key": "fixture-third-party-key",
        "model": "third-party-model", "user_id": "user-opaque-id",
        "session_id": "conversation-opaque-id", "run_id": "run-opaque-id",
        "tracing_enabled": True,
        "tracing_include_sensitive_data": False,
        "langfuse_public_key": os.getenv("LANGFUSE_PUBLIC_KEY", "fixture-public-key"),
        "langfuse_secret_key": "fixture-langfuse-secret",
        "langfuse_base_url": "https://langfuse.test", "langfuse_project_id": "project-test",
    }
    return RuntimeConfig(**(values | overrides))


@pytest.fixture
def capture(monkeypatch, request):
    monkeypatch.delenv("OPENAI_AGENTS_DISABLE_TRACING", raising=False)
    monkeypatch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", f"pk-fixture-{uuid.uuid4().hex}")
    native = DefaultTraceProvider()
    native.set_processors([])
    monkeypatch.setattr(tracing_setup, "GLOBAL_TRACE_PROVIDER", native)
    exporter = InMemorySpanExporter()
    sensitive = getattr(request.node, "callspec", SimpleNamespace(params={})).params.get("sensitive", False)
    backend = tracing.configure_tracing(config(tracing_include_sensitive_data=sensitive), span_exporter=exporter)
    assert backend is not None

    def spans():
        assert backend.provider.force_flush(timeout_millis=5000)
        return exporter.get_finished_spans()

    yield SimpleNamespace(backend=backend, exporter=exporter, spans=spans, native=native)
    asyncio.run(tracing.shutdown_tracing(backend))


def test_settings_never_use_model_or_openai_credentials_for_langfuse(monkeypatch, tmp_path):
    for name in ("AGENT_TRACING_ENABLED", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
                 "AGENT_TRACING_INCLUDE_SENSITIVE_DATA", "AGENT_TRACING_WORKFLOW_NAME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENT_API_KEY", "fixture-provider")
    monkeypatch.setenv("OPENAI_TRACING_API_KEY", "fixture-old-tracing")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-openai")
    monkeypatch.setenv("OPENAI_AGENTS_TRACE_INCLUDE_SENSITIVE_DATA", "true")
    settings = Settings(data_dir=tmp_path)
    assert settings.api_key == "fixture-provider"
    assert settings.langfuse_public_key == settings.langfuse_secret_key == ""
    assert settings.tracing_enabled and settings.tracing_include_sensitive_data
    assert settings.tracing_workflow_name == "FAMSUN conversation"
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "fixture-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "fixture-secret")
    monkeypatch.setenv("AGENT_TRACING_ENABLED", "true")
    explicit = Settings(data_dir=tmp_path)
    assert explicit.langfuse_public_key == "fixture-public" and explicit.tracing_enabled
    assert "fixture-secret" not in repr(explicit)
    monkeypatch.setenv("AGENT_TRACING_INCLUDE_SENSITIVE_DATA", "false")
    assert not Settings(data_dir=tmp_path).tracing_include_sensitive_data


@pytest.mark.parametrize("overrides,sdk_disabled,expected", [
    ({"tracing_enabled": False}, None, "disabled"),
    ({"langfuse_secret_key": ""}, None, "missing_key"),
    ({"langfuse_public_key": ""}, None, "missing_key"),
    ({}, "true", "disabled"), ({}, "1", "disabled"),
])
def test_disabled_or_missing_keys_emit_no_spans(capture, monkeypatch, overrides, sdk_disabled, expected):
    if sdk_disabled:
        monkeypatch.setenv("OPENAI_AGENTS_DISABLE_TRACING", sdk_disabled)
    with tracing.run_trace(config(**overrides)) as active:
        assert active.event()["provider"] == "langfuse"
        assert active.event()["status"] == expected
        assert active.event()["url"] is None and active.trace_id is None
        assert active.run_config()["tracing_disabled"]
        with function_span("must-not-export", input="private input"):
            pass
    assert capture.spans() == ()


def test_stable_run_identity_and_public_self_hosted_link(capture):
    events = []
    for run_id in ("one", "one", "two"):
        with tracing.run_trace(config(run_id=run_id, langfuse_public_base_url="http://localhost:3000")) as active:
            events.append(active.event())
            assert get_current_trace().trace_id == f"trace_{active.trace_id}"
            assert active.url == f"http://localhost:3000/project/project-test/traces/{active.trace_id}"
            assert len(active.trace_id) == 32
            assert "secret" not in json.dumps(active.event())
    assert events[0]["trace_id"] == events[1]["trace_id"] != events[2]["trace_id"]
    spans = capture.spans()
    assert {format(span.context.trace_id, "032x") for span in spans} == {e["trace_id"] for e in events}
    assert all(span.attributes.get("session.id") == "conversation-opaque-id" for span in spans)
    assert all(span.attributes.get("user.id") == "user-opaque-id" for span in spans)
    assert all(span.attributes.get("langfuse.environment") == "development" for span in spans)


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://user:secret@host", "https://host/?key=secret"])
def test_unsafe_public_urls_are_not_exposed(capture, url):
    with tracing.run_trace(config(langfuse_public_base_url=url)) as active:
        assert active.url is None


def test_no_project_id_keeps_recording_without_a_broken_dashboard_link(capture):
    with tracing.run_trace(config(langfuse_project_id="")) as active:
        assert active.status == "enabled" and active.url is None
    assert capture.spans()


def test_native_sdk_manual_disable_is_respected(capture):
    capture.native.set_disabled(True)
    with tracing.run_trace(config()) as active:
        assert active.status == "disabled" and active.trace_id is None and active.url is None
    assert capture.spans() == ()


@pytest.mark.parametrize("name,value", [("LANGFUSE_TRACING_ENABLED", "false"), ("OTEL_SDK_DISABLED", "true")])
def test_observability_sdk_off_switches_are_reported_honestly(capture, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with tracing.run_trace(config()) as active:
        assert active.status == "disabled" and active.trace_id is None
    assert capture.spans() == ()


def test_initialization_failure_never_logs_provider_details_or_blocks_tasks(monkeypatch, caplog):
    native = DefaultTraceProvider()
    native.set_processors([])
    monkeypatch.setattr(tracing_setup, "GLOBAL_TRACE_PROVIDER", native)

    def broken_client(**kwargs):
        raise ValueError("private-key-and-provider-details")

    monkeypatch.setattr(tracing, "Langfuse", broken_client)
    assert tracing.configure_tracing(config()) is None
    with tracing.run_trace(config()) as active:
        assert active.status == "unavailable" and active.trace_id is None
    assert "private-key-and-provider-details" not in caplog.text
    assert "initialization failed" in caplog.text


async def test_concurrent_runs_have_isolated_trace_user_and_session(capture):
    ready = asyncio.Event()
    entered = []

    async def run(identity):
        with (
            tracing.run_trace(config(run_id=identity, session_id=f"chat-{identity}", user_id=f"user-{identity}")),
            function_span(f"tool-{identity}"),
        ):
            entered.append(identity)
            if len(entered) == 2:
                ready.set()
            await ready.wait()
    await asyncio.wait_for(asyncio.gather(run("one"), run("two")), 5)
    spans = capture.spans()
    for identity in ("one", "two"):
        tool = next(span for span in spans if span.name == f"tool-{identity}")
        same_trace = [span for span in spans if span.context.trace_id == tool.context.trace_id]
        assert len(same_trace) == 3
        assert all(span.attributes.get("session.id") == f"chat-{identity}" for span in same_trace)
        assert all(span.attributes.get("user.id") == f"user-{identity}" for span in same_trace)


def response(items, identity):
    return httpx.Response(200, json={
        "id": identity, "object": "response", "created_at": 1, "status": "completed",
        "model": "third-party-model", "output": items, "parallel_tool_calls": True,
        "tool_choice": "auto", "tools": [], "temperature": 1, "top_p": 1,
        "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
                  "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                  "output_tokens_details": {"reasoning_tokens": 0}},
    })


@pytest.mark.parametrize("sensitive", [False, True])
@pytest.mark.parametrize("approved", [False, True])
async def test_real_sdk_approval_resume_usage_and_content_opt_in(capture, sensitive, approved):
    requests, executions = [], []

    @function_tool(needs_approval=True)
    def publish_report(title: str) -> str:
        """Publish a report with the supplied title."""
        executions.append(title)
        return "private-tool-output"

    def transport(request):
        assert request.url == httpx.URL("https://third-party.test/v1/responses")
        assert request.headers["authorization"] == "Bearer fixture-third-party-key"
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return response([{"id": "fc_publish", "type": "function_call", "status": "completed",
                              "name": "publish_report", "arguments": '{"title":"private-tool-input"}',
                              "call_id": "call_publish"}], "resp_private_first")
        return response([{"id": "msg_final", "type": "message", "status": "completed", "role": "assistant",
                          "content": [{"type": "output_text", "text": "private-final-answer",
                                       "annotations": []}]}], "resp_private_second")

    async with AsyncOpenAI(api_key="fixture-third-party-key", base_url="https://third-party.test/v1",
                           http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport))) as client:
        agent = Agent(name="Report assistant", model=OpenAIResponsesModel("third-party-model", client),
                      tools=[publish_report])
        with tracing.run_trace(config(tracing_include_sensitive_data=sensitive)) as active:
            run_config = RunConfig(**active.run_config())
            initial = await asyncio.wait_for(Runner.run(agent, "private-user-input", run_config=run_config), 5)
            assert len(initial.interruptions) == 1 and executions == []
            state = initial.to_state()
            if approved:
                state.approve(initial.interruptions[0])
            else:
                state.reject(initial.interruptions[0])
            final = await asyncio.wait_for(Runner.run(agent, state, run_config=run_config), 5)
            assert final.final_output == "private-final-answer"
            identity = active.trace_id
    assert executions == (["private-tool-input"] if approved else [])
    spans = capture.spans()
    assert {format(span.context.trace_id, "032x") for span in spans} == {identity}
    models = [span for span in spans if span.attributes.get("openinference.span.kind") == "LLM"]
    assert len(models) == 2
    for span in models:
        assert span.attributes["llm.token_count.prompt"] == 10
        assert span.attributes["llm.token_count.completion"] == 5
        assert span.attributes["llm.token_count.total"] == 15
        assert span.attributes["llm.token_count.prompt_details.cache_read"] == 0
        assert span.attributes["llm.token_count.prompt_details.cache_write"] == 0
        assert span.attributes["llm.token_count.completion_details.reasoning"] == 0
    exported = json.dumps([dict(span.attributes) for span in spans])
    for marker in ("private-user-input", "private-final-answer", "private-tool-input"):
        assert (marker in exported) is sensitive
    assert ("private-tool-output" in exported) is (sensitive and approved)
    assert "fixture-third-party-key" not in exported and "fixture-langfuse-secret" not in exported


@pytest.mark.parametrize("error", [RuntimeError("private-provider-error"), asyncio.CancelledError()])
def test_failure_and_cancellation_end_trace_without_exporting_error_body(capture, error):
    with pytest.raises(type(error)), tracing.run_trace(config()):
        raise error
    spans = capture.spans()
    assert get_current_trace() is None
    assert spans and all(span.end_time is not None for span in spans)
    assert "private-provider-error" not in json.dumps([dict(span.attributes) for span in spans])


def test_run_completion_never_flushes_or_authenticates_synchronously(capture, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A run must not block on synchronous observability network calls")
    monkeypatch.setattr(capture.backend.client, "flush", forbidden)
    monkeypatch.setattr(capture.backend.client, "auth_check", forbidden)
    monkeypatch.setattr(capture.backend.client, "get_trace_url", forbidden)
    with tracing.run_trace(config()):
        pass
    assert capture.spans()


@pytest.mark.parametrize("sensitive", [False, True])
def test_long_history_and_many_tools_keep_usage_identity_and_complete_content(capture, sensitive):
    history = [{"role": "user", "content": f"private-message-{i}"} for i in range(500)]
    tools = [{"type": "function", "name": f"tool_{i}", "description": f"private-tool-{i}",
              "parameters": {"type": "object", "properties": {}}, "strict": True} for i in range(200)]
    payload = response([{
        "id": "msg_complete", "type": "message", "status": "completed", "role": "assistant",
        "content": [{"type": "output_text", "text": "private-complete-output", "annotations": []}],
    }], "resp_long_history").json() | {"tools": tools}
    with tracing.run_trace(config(tracing_include_sensitive_data=sensitive)), response_span() as span:
        span.span_data.usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        if sensitive:
            span.span_data.input = history
            span.span_data.response = Response.model_validate(payload)
    model = next(span for span in capture.spans() if span.attributes.get("openinference.span.kind") == "LLM")
    attributes = dict(model.attributes)
    assert model.dropped_attributes == 0
    assert attributes["llm.token_count.prompt"] == 10
    assert attributes["llm.token_count.completion"] == 5
    assert attributes["user.id"] == "user-opaque-id"
    assert attributes["session.id"] == "conversation-opaque-id"
    assert attributes["langfuse.environment"] == "development"
    assert not any(key.startswith(("llm.input_messages.", "llm.output_messages.", "llm.tools."))
                   for key in attributes)
    if sensitive:
        assert attributes["llm.model_name"] == "third-party-model"
        assert json.loads(attributes["input.value"]) == history
        output = json.loads(attributes["output.value"])
        assert len(output["tools"]) == 200
        assert output["output"][0]["content"][0]["text"] == "private-complete-output"
    else:
        assert "private-" not in json.dumps(attributes)


@pytest.mark.parametrize("overrides,expected", [
    ({}, "enabled"), ({"langfuse_secret_key": ""}, "missing_key"),
    ({"tracing_enabled": False}, "disabled"),
])
async def test_runtime_stream_keeps_responses_provider_and_emits_trace(capture, monkeypatch, tmp_path,
                                                                     overrides, expected):
    events, requests = [], []

    @asynccontextmanager
    async def sandbox(workspace, **kwargs):
        workspace.mkdir(parents=True, exist_ok=True)
        client = UnixLocalSandboxClient(inherit_host_environment=False)
        session = await client.create(manifest=Manifest(root=str(workspace)))
        async with session:
            yield session

    def transport(request):
        assert request.url == httpx.URL("https://third-party.test/v1/responses")
        assert request.headers["authorization"] == "Bearer fixture-third-party-key"
        body = json.loads(request.content)
        assert body["model"] == "third-party-model" and body["stream"] is True
        requests.append(body)
        item = {"id": "msg_final", "type": "message", "status": "completed", "role": "assistant",
                "phase": "final_answer", "content": [{"type": "output_text", "text": "private-runtime-answer",
                                                       "annotations": []}]}
        completed = response([item], "resp_runtime").json()
        stream = [
            {"type": "response.created", "response": {**completed, "output": [], "status": "in_progress"}},
            {"type": "response.output_item.added", "output_index": 0, "item": {**item, "content": []}},
            {"type": "response.output_text.delta", "output_index": 0, "content_index": 0,
             "item_id": "msg_final", "delta": "private-runtime-answer"},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": completed},
        ]
        content = "".join(f"data: {json.dumps(event | {'sequence_number': index})}\n\n"
                          for index, event in enumerate(stream))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=content)

    monkeypatch.setattr(runtime, "open_chat_sandbox", sandbox)
    monkeypatch.setattr(runtime, "AsyncOpenAI", lambda **kwargs: AsyncOpenAI(
        **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport))))

    async def emit(name, data):
        events.append((name, data))

    async def approve(*args):
        pytest.fail("No approval expected")

    result = await asyncio.wait_for(runtime.run_agent(
        config=config(state_dir=tmp_path / "history", **overrides), workspace=tmp_path / "workspace",
        messages=[{"role": "user", "content": "private-runtime-input"}], emit=emit,
        cancel_event=asyncio.Event(), request_approval=approve), 10)
    assert result == "private-runtime-answer" and len(requests) == 1
    event = next(data for name, data in events if name == "run.tracing")
    assert event["status"] == expected and "fixture-" not in json.dumps(event)
    if expected == "enabled":
        models = [span for span in capture.spans() if span.attributes.get("openinference.span.kind") == "LLM"]
        assert len(models) == 1 and models[0].attributes["llm.token_count.prompt"] == 10
        assert "private-runtime" not in json.dumps([dict(span.attributes) for span in capture.spans()])
    else:
        assert event["url"] is None and capture.spans() == ()
