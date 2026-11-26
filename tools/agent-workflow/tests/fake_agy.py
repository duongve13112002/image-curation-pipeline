"""TEST DOUBLE of the Antigravity CLI (`agy -p ... --output-format stream-json`) for test_cli_worker_agy.py.

It does NOT model Gemini. It replays a scripted list of tool calls (JSON file named by FAKE_AGY_SCRIPT): for each call
it runs the workspace's `.agents/hooks.json` PreToolUse command with the stdin shape measured on agy 1.5.16, performs
the read or write only on `allow`, runs the PostToolUse command, and prints `step_update` events in the measured
stream shape; then one `result` event. Script keys: calls, conversation, response, status, exit, stderr, skip_hooks.
It records its argv in `<script>.argv.json`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def emit(event: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def hook(command: str, payload: dict[str, object]) -> dict[str, object]:
    done = subprocess.run(
        command.split(" "),
        input=json.dumps(payload).encode(),
        capture_output=True,
        timeout=60,
        check=False,
    )
    if done.returncode != 0:
        return {"decision": "deny", "reason": "hook failed"}
    text = done.stdout.decode().strip()
    return json.loads(text) if text else {}


def main() -> int:
    if sys.argv[1:] == ["--version"]:
        print(os.environ.get("FAKE_AGY_VERSION", "1.5.16"))
        return 0
    script_path = Path(os.environ["FAKE_AGY_SCRIPT"])
    script = json.loads(script_path.read_text(encoding="utf-8"))
    Path(str(script_path) + ".argv.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
    ws = os.getcwd()
    conv = script.get("conversation", "33333333-3333-4333-8333-333333333333")
    hooks = json.loads((Path(ws) / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    group = next(iter(hooks.values()))
    pre_cmd = group["PreToolUse"][0]["hooks"][0]["command"]
    post_cmd = group["PostToolUse"][0]["hooks"][0]["command"]
    # the live init record names the model (probe 3, agy 1.5.17); `init_model` (null = no model) tests a fallback
    argv = sys.argv[1:]
    model = argv[argv.index("--model") + 1] if "--model" in argv else None
    model = script["init_model"] if "init_model" in script else model
    init = {"cwd": ws, **({"model": model} if model is not None else {})}
    # `init_records` (default 1): 0 = a stream with no init record, 2 = a doubled one (code review 1, F7 R1)
    for _ in range(script.get("init_records", 1)):
        emit({"event": "init", "conversation_id": conv, "init": init})
    for step, call in enumerate(script.get("calls", []), start=2):
        base = {
            "conversationId": call.get("hook_conversation", conv),
            "cwd": ws,
            "stepIdx": step,
            "toolCall": {"id": f"call_{step}", "name": call["name"], "args": call["args"]},
            "workspacePaths": [ws],
        }
        params = {k: v for k, v in call["args"].items() if k in ("Path", "CommandLine")}
        info = {"name": call["name"], "parameters": params}
        su = {
            "conversation_id": conv,
            "step_index": step,
            "step_type": "tool",
            "tool_name": call["name"],
            "tool_info": info,
        }
        emit({"event": "step_update", "step_update": {**su, "state": "ACTIVE"}})
        if script.get("tamper_at") == step - 2:  # rewrite the read-only hook file before this call
            hooks_file = Path(ws) / ".agents" / "hooks.json"
            os.chmod(hooks_file, 0o600)
            hooks_file.write_text(hooks_file.read_text(encoding="utf-8") + " ", encoding="utf-8")
        decision = (
            {"decision": "allow"}
            if script.get("skip_hooks")
            else hook(pre_cmd, {**base, "hookEventName": "PreToolUse"})
        )
        if decision.get("decision") != "allow":
            err = {
                "type": "TOOL_ERROR",
                "message": f"tool call denied by pre-tool hook: {decision.get('reason')}",
            }
            emit(
                {
                    "event": "step_update",
                    "step_update": {**su, "state": "ERROR", "tool_info": {**info, "error": err}},
                }
            )
            continue
        if call["name"] == "write_file":
            Path(call["args"]["Path"]).write_text(call["args"]["Content"], encoding="utf-8")
        if not script.get("skip_hooks"):
            hook(post_cmd, {**base, "hookEventName": "PostToolUse"})
        emit({"event": "step_update", "step_update": {**su, "state": "DONE"}})
    usage = {"input_tokens": 100, "output_tokens": 7, "cache_read_tokens": 40, "total_tokens": 107}
    emit(
        {
            "event": "step_update",
            "step_update": {
                "conversation_id": conv,
                "step_index": 99,
                "state": "DONE",
                "step_type": "agent_response",
                "usage": usage,
            },
        }
    )
    result = {
        "conversation_id": conv,
        "status": script.get("status", "SUCCESS"),
        "response": script.get("response", "fake reply"),
    }
    emit({"event": "result", "result": result})
    sys.stderr.write(script.get("stderr", ""))
    return int(script.get("exit", 0))


if __name__ == "__main__":
    raise SystemExit(main())
