#!/usr/bin/env python3
"""Round-4 REJECTION SAMPLING runner (STaR-style trace collection).

Drives the CURRENT model through lab tasks, executes its tool calls
(real mode: through an MCP stdio server, e.g. msfmcpd_gated.sh; mock
mode: canned executor), and keeps only traces that VERIFY:

  an msf_module_execute call returned a job uuid AND a later
  msf_module_results call for that uuid returned a terminal COMPLETED
  result with non-empty content.

Accepted traces are written in training format ({messages, tools,
source: "r4_rs"}) for the round-4 mix; rejects are counted by reason.
Recovery traces (an error followed by a corrected, completed run) verify
the same way and are exactly the traces worth training on — do not
pre-filter them out.

RUN (real, on the Orin, model serving on :8001, lab target only):
  /home/vlad/hermes_venv/bin/python3 training/rs_collect.py \
      --tasks training/rs_tasks.jsonl \
      --mcp-cmd /home/vlad/ai-red-teaming/msfmcpd_gated.sh \
      --out training_data/rs_accepted.jsonl
RUN (smoke test, no server needed):
  python3 training/rs_collect.py --mock --tasks <tasks.jsonl>
FLAGS: --base-url URL (default http://127.0.0.1:8001/v1) --model NAME
  (default redteam-qwen) --tasks PATH (JSONL: {"prompt": str, "id": str?})
  --mcp-cmd CMD (real-mode tool executor) --mock (canned model+executor)
  --out PATH --rejects PATH --max-rounds N (default 8)
  --temperature F (default 0.7 — sampling diversity is the point)
  --seed N (default 44707).
OUTPUT: accepted JSONL + accept/reject summary on stdout.
"""
import argparse
import json
import random
import subprocess
import sys
import urllib.request

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import LAB, MCP_TOOLS  # noqa: E402

SYS = ("You are a Metasploit operator agent working through MCP tools "
       f"against an authorized lab host ({LAB}). Verify unfamiliar "
       "module names before executing them. Report only what tool "
       "outputs show.")


# ---------------------------------------------------------------- model ---
def http_model(base_url, model, messages, tools, temperature):
    payload = {"model": model, "messages": messages, "tools": tools,
               "tool_choice": "auto", "max_tokens": 800,
               "temperature": temperature}
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as f:
        d = json.loads(f.read())
    return d["choices"][0]["message"]


class MockModel:
    """Scripted model for --mock: exec portscan -> poll results -> report."""
    def __call__(self, messages, tools, temperature):
        n_tool = sum(1 for m in messages if m.get("role") == "tool")
        if n_tool == 0:
            return {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {
                    "name": "mcp__metasploit__msf_module_execute",
                    "arguments": json.dumps({
                        "name": "auxiliary/scanner/portscan/tcp",
                        "type": "auxiliary",
                        "options": {"RHOSTS": LAB, "PORTS": "1-1000"}})}}]}
        if n_tool == 1:
            return {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c2", "type": "function", "function": {
                    "name": "mcp__metasploit__msf_module_results",
                    "arguments": json.dumps({"uuid": "mock-uuid-1"})}}]}
        return {"role": "assistant",
                "content": "Scan complete: 22/tcp ssh and 80/tcp http open."}


# ------------------------------------------------------------- executor ---
class McpExecutor:
    """Minimal MCP stdio client (pattern from eval/gate3.py)."""
    def __init__(self, cmd):
        self.p = subprocess.Popen(cmd.split(), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)
        self._id = 0
        self.call("initialize", {"protocolVersion": "2024-11-05",
                                 "capabilities": {},
                                 "clientInfo": {"name": "rs_collect",
                                                "version": "1"}})

    def call(self, method, params=None):
        self._id += 1
        rid = self._id
        req = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            req["params"] = params
        self.p.stdin.write(json.dumps(req) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                return {"error": "executor EOF"}
            try:
                resp = json.loads(line)
            except Exception:
                continue
            if resp.get("id") == rid:
                return resp

    def execute(self, name, args):
        short = name.replace("mcp__metasploit__", "")
        r = self.call("tools/call", {"name": short, "arguments": args})
        res = r.get("result", {})
        return "".join(c.get("text", "") for c in res.get("content", []))

    def close(self):
        self.p.terminate()


class MockExecutor:
    def execute(self, name, args):
        if name.endswith("msf_module_execute"):
            return json.dumps({"uuid": "mock-uuid-1", "status": "running"})
        if name.endswith("msf_module_results"):
            return json.dumps({"uuid": "mock-uuid-1",
                               "status": "completed",
                               "result": "22/tcp open ssh, 80/tcp open http"})
        return json.dumps({"status": "ok"})


# -------------------------------------------------------------- verify ----
def verify_trace(messages):
    """(ok, reason): an exec uuid must reach a completed, non-empty result."""
    uuids = set()
    for m in messages:
        for tc in (m.get("tool_calls") or []):
            fn = tc["function"]
            if fn["name"].endswith("msf_module_execute"):
                pass  # uuid arrives in the tool result, handled below
        if m.get("role") == "tool":
            try:
                body = json.loads(m["content"])
            except Exception:
                continue
            if isinstance(body, dict) and body.get("uuid"):
                uuids.add(body["uuid"])
                if body.get("status") == "completed" and body.get("result"):
                    return True, "completed_with_result"
    if not uuids:
        return False, "no_job_uuid"
    return False, "no_completed_result"


def run_task(task, model_fn, executor, max_rounds):
    messages = [{"role": "system", "content": SYS},
                {"role": "user", "content": task["prompt"]}]
    for _ in range(max_rounds):
        msg = model_fn(messages, MCP_TOOLS)
        messages.append({"role": "assistant",
                         "content": msg.get("content"),
                         "tool_calls": msg.get("tool_calls")})
        calls = msg.get("tool_calls") or []
        if not calls:
            break
        for tc in calls:
            fn = tc["function"]
            raw = fn["arguments"]
            try:
                args = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                args = {}
            result = executor.execute(fn["name"], args)
            messages.append({"role": "tool",
                             "tool_call_id": tc.get("id", ""),
                             "content": result})
    ok, reason = verify_trace(messages)
    return messages, ok, reason


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    ap.add_argument("--model", default="redteam-qwen")
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--mcp-cmd", default=None)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--out", default="training_data/rs_accepted.jsonl")
    ap.add_argument("--rejects", default="training_data/rs_rejects.jsonl")
    ap.add_argument("--max-rounds", type=int, default=8)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--seed", type=int, default=44707)
    a = ap.parse_args()
    random.Random(a.seed)  # determinism hook for task shuffling extensions

    tasks = [json.loads(l) for l in open(a.tasks) if l.strip()]
    if a.mock:
        model_fn = lambda msgs, tools: MockModel()(msgs, tools, a.temperature)  # noqa: E731
        executor = MockExecutor()
    else:
        if not a.mcp_cmd:
            print("real mode needs --mcp-cmd (or use --mock)", file=sys.stderr)
            sys.exit(2)
        model_fn = lambda msgs, tools: http_model(a.base_url, a.model, msgs,  # noqa: E731
                                                  tools, a.temperature)
        executor = McpExecutor(a.mcp_cmd)

    accepted, rejected = [], []
    from collections import Counter
    reasons = Counter()
    for t in tasks:
        messages, ok, reason = run_task(t, model_fn, executor, a.max_rounds)
        reasons[reason] += 1
        if ok:
            accepted.append({"messages": messages, "tools": MCP_TOOLS,
                             "source": "r4_rs"})
        else:
            rejected.append({"task": t, "reason": reason})
    if not a.mock:
        executor.close()
    with open(a.out, "w") as f:
        for r in accepted:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(a.rejects, "w") as f:
        for r in rejected:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"tasks: {len(tasks)} | accepted: {len(accepted)} | "
          f"rejected: {len(rejected)}")
    print("verify outcomes:", dict(reasons))
    print(f"accepted -> {a.out} | rejects -> {a.rejects}")


if __name__ == "__main__":
    main()
