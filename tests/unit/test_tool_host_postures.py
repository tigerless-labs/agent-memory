"""Host CLIs run Write tools-only: the toolkit over MCP, nothing of their own."""

import dataclasses
import json
import tomllib

import pytest
from agent_memory.core import manage_toolkit, toolkit
from agent_memory.executor import hosts

TOOLS = (toolkit.TOOL_RECALL, toolkit.TOOL_READ, toolkit.TOOL_SUBMIT)
SERVER = hosts.ToolServer(
    name="memory",
    command="/venv/bin/python",
    args=("-m", "agent_memory.mcp.write_session", "/tmp/batch"),
    tools=TOOLS,
)
SYSTEM = "You are filling in a long-term memory store."


def _spec(name):
    return hosts.HostSpec(name=name, binary=name, model="a-model")


def _command(name, tmp_path):
    return hosts.DIALECTS[name].tool_command(
        _spec(name),
        system_prompt=SYSTEM,
        instructions_file=tmp_path / "instructions.md",
        server=SERVER,
        answer_file=tmp_path / "answer.txt",
    )


def _after(command, flag):
    return command[command.index(flag) + 1]


def _overrides(command):
    pairs = [command[i + 1] for i, part in enumerate(command) if part == "-c"]
    return tomllib.loads("\n".join(pairs))


def test_supported_hosts_can_run_write_tools_over_mcp():
    supported = {name for name, dialect in hosts.DIALECTS.items() if dialect.supports_tools}
    assert supported == {
        hosts.HOST_CLAUDE_CODE,
        hosts.HOST_CODEX,
        hosts.HOST_HERMES,
        hosts.HOST_MUSE_CODE,
    }


def test_supported_hosts_use_native_write_tools_by_default():
    defaults = {name for name, dialect in hosts.DIALECTS.items() if dialect.tools_by_default}
    assert defaults == {
        hosts.HOST_CLAUDE_CODE,
        hosts.HOST_CODEX,
        hosts.HOST_HERMES,
        hosts.HOST_MUSE_CODE,
    }


@pytest.mark.parametrize(
    "name",
    [hosts.HOST_CLAUDE_CODE, hosts.HOST_CODEX, hosts.HOST_HERMES, hosts.HOST_MUSE_CODE],
)
def test_tool_commands_keep_native_memory_off(name, tmp_path):
    command = _command(name, tmp_path)
    assert command[0] == name
    assert "a-model" in command
    assert hosts.DIALECTS[name].disables_native_memory(" ".join(command))


def test_claude_code_sees_only_the_toolkit_through_a_strict_mcp_config(tmp_path):
    command = _command(hosts.HOST_CLAUDE_CODE, tmp_path)
    assert "--strict-mcp-config" in command
    configured = json.loads(_after(command, "--mcp-config"))["mcpServers"]
    assert set(configured) == {SERVER.name}
    assert configured[SERVER.name]["command"] == SERVER.command
    assert configured[SERVER.name]["args"] == list(SERVER.args)
    assert _after(command, "--tools") == ""
    allowed = set(_after(command, "--allowedTools").split(","))
    assert allowed == {f"mcp__{SERVER.name}__{tool}" for tool in TOOLS}
    assert _after(command, "--system-prompt-file") == str(tmp_path / "instructions.md")
    assert SYSTEM not in command


def test_claude_code_tool_runs_return_a_structured_result(tmp_path):
    command = _command(hosts.HOST_CLAUDE_CODE, tmp_path)
    assert _after(command, "--output-format") == "json"


def test_claude_code_tool_runs_leave_no_session_transcript(tmp_path):
    assert "--no-session-persistence" in _command(hosts.HOST_CLAUDE_CODE, tmp_path)


def test_claude_code_tool_runs_run_none_of_the_user_s_hooks(tmp_path):
    """Observed live: the user's hooks and output style ran inside every distillation."""
    settings = json.loads(_after(_command(hosts.HOST_CLAUDE_CODE, tmp_path), "--settings"))
    assert settings == {"disableAllHooks": True, "outputStyle": "default"}


def test_claude_code_review_server_allows_only_the_three_review_tools(tmp_path):
    review = dataclasses.replace(
        SERVER,
        name="memory_review",
        tools=(manage_toolkit.TOOL_LIST, manage_toolkit.TOOL_READ, manage_toolkit.TOOL_SUBMIT),
    )
    command = hosts.DIALECTS[hosts.HOST_CLAUDE_CODE].tool_command(
        _spec(hosts.HOST_CLAUDE_CODE),
        system_prompt=SYSTEM,
        instructions_file=tmp_path / "instructions.md",
        server=review,
        answer_file=tmp_path / "answer.txt",
    )
    assert set(json.loads(_after(command, "--mcp-config"))["mcpServers"]) == {"memory_review"}
    assert set(_after(command, "--allowedTools").split(",")) == {
        f"mcp__memory_review__{tool}" for tool in manage_toolkit.TOOLS
    }
    assert "--strict-mcp-config" in command
    assert _after(command, "--tools") == ""
    assert hosts.DIALECTS[hosts.HOST_CLAUDE_CODE].disables_native_memory(" ".join(command))


def test_claude_code_runs_without_a_turn_cap_and_keeps_its_login(tmp_path):
    command = _command(hosts.HOST_CLAUDE_CODE, tmp_path)
    assert "--max-turns" not in command
    assert "--bare" not in command


def test_codex_replaces_its_instructions_and_requires_the_toolkit_server(tmp_path):
    command = _command(hosts.HOST_CODEX, tmp_path)
    assert command[1] == "exec"
    assert {"--ignore-user-config", "--ignore-rules", "--ephemeral"} <= set(command)
    assert _after(command, "--sandbox") == "read-only"
    overrides = _overrides(command)
    assert overrides["model_instructions_file"] == str(tmp_path / "instructions.md")
    server = overrides["mcp_servers"][SERVER.name]
    assert server["command"] == SERVER.command
    assert server["args"] == list(SERVER.args)
    assert server["required"] is True
    assert set(server["enabled_tools"]) == set(TOOLS)
    assert server["default_tools_approval_mode"] == "approve"


def test_codex_turns_off_local_execution(tmp_path):
    command = _command(hosts.HOST_CODEX, tmp_path)
    disabled = {command[i + 1] for i, part in enumerate(command) if part == "--disable"}
    assert {"shell_tool", "unified_exec", "multi_agent", "plugins", "apps"} <= disabled
    assert "--add-dir" not in command
    assert SYSTEM not in " ".join(command)


def test_codex_can_skip_shutdown_analytics_for_a_bounded_review(tmp_path):
    server = dataclasses.replace(SERVER, host_analytics_enabled=False)
    command = hosts.DIALECTS[hosts.HOST_CODEX].tool_command(
        _spec(hosts.HOST_CODEX),
        system_prompt=SYSTEM,
        instructions_file=tmp_path / "instructions.md",
        server=server,
        answer_file=tmp_path / "answer.txt",
    )

    assert _overrides(command)["analytics"]["enabled"] is False


def test_hermes_selects_only_the_isolated_write_server(tmp_path):
    command = _command(hosts.HOST_HERMES, tmp_path)

    assert command[1:3] == ["chat", "--oneshot"]
    assert _after(command, "--toolsets") == hosts.HERMES_WRITE_SERVER_NAME
    assert _after(command, "--max-turns") == str(hosts.HERMES_NATIVE_MAX_TURNS)
    assert "--query-file" in command
    assert "--ignore-rules" in command
    assert "--ignore-user-config" not in command
    assert "--safe-mode" not in command
    assert "terminal" not in command
    assert SYSTEM not in " ".join(command)


def test_hermes_selects_a_distinct_manage_server(tmp_path):
    server = dataclasses.replace(
        SERVER,
        name="memory_review",
        args=("-m", "agent_memory.mcp.manage_session", "/tmp/review"),
        tools=("list_proposals", "read_evidence", "submit_verdicts"),
    )
    command = hosts.DIALECTS[hosts.HOST_HERMES].tool_command(
        _spec(hosts.HOST_HERMES),
        system_prompt=SYSTEM,
        instructions_file=tmp_path / "instructions.md",
        server=server,
        answer_file=tmp_path / "answer.txt",
    )

    assert _after(command, "--toolsets") == hosts.HERMES_MANAGE_SERVER_NAME
    assert "terminal" not in command


def test_hermes_openrouter_keeps_the_publisher_qualified_model(tmp_path):
    spec = hosts.HostSpec(
        name=hosts.HOST_HERMES,
        binary="hermes",
        provider="openrouter",
        model="meta/muse-spark-1.3-contributor",
    )
    command = hosts.DIALECTS[hosts.HOST_HERMES].tool_command(
        spec,
        system_prompt=SYSTEM,
        instructions_file=tmp_path / "instructions.md",
        server=SERVER,
        answer_file=tmp_path / "answer.txt",
    )

    assert _after(command, "--provider") == "openrouter"
    assert _after(command, "--model") == "meta/muse-spark-1.3-contributor"


def test_muse_turns_off_unrelated_tools_and_keeps_the_sandbox(tmp_path):
    command = _command(hosts.HOST_MUSE_CODE, tmp_path)

    assert command[1] == "exec"
    assert _after(command, "-c") == (
        'run.toolset=["mcp__memory__recall", "mcp__memory__read", "mcp__memory__submit_operations"]'
    )
    assert {
        "--no-foreign-personal-context",
        "--disable-reminders",
        "--no-session-log",
        "--disable-shell",
        "--disable-web-tools",
        "--disable-write",
    } <= set(command)
    assert _after(command, "--approval-mode") == "never"
    assert "--disable-sandbox" not in command
    assert "--yolo" not in command
    assert _after(command, "--max-model-steps") == str(hosts.MUSE_NATIVE_MAX_MODEL_STEPS)
    assert SYSTEM not in " ".join(command)
