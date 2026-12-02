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
        if n_tool == 2:
            return {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c3", "type": "function", "function": {
                    "name": "mcp__metasploit__msf_host_info",
                    "arguments": json.dumps({"addresses": [LAB]})}}]}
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
        raw = "".join(c.get("text", "") for c in res.get("content", []))
        return self._to_trained_shape(short, args, raw)

    @staticmethod
    def _to_trained_shape(short, args, raw):
        """Live msfmcpd shapes -> round-4 training shapes (collector-side only;
        the deployed gate/proxy is untouched). Keeps RS traces in-distribution
        with gen_r4_async_lifecycle.py:
          exec:    {uuid, status, module, job_id, note}
          results: {uuid, status, result|null}
          stats:   {waiting, running, results: [...]}
        """
        try:
            body = json.loads(raw)
        except Exception:
            return raw
        if not isinstance(body, dict):
            return raw
        a = args if isinstance(args, dict) else {}
        data = body.get("data")
        if short == "msf_module_execute" and isinstance(body.get("uuid"), str):
            return json.dumps({"uuid": body["uuid"], "status": "running",
                               "module": body.get("module"),
                               "job_id": body.get("job_id"),
                               "note": body.get("note")})
        if short == "msf_module_results" and isinstance(data, dict):
            status = data.get("status") or ("completed" if data.get("result")
                                            else "running")
            return json.dumps({"uuid": a.get("uuid"), "status": status,
                               "result": data.get("result")})
        if short == "msf_running_stats" and isinstance(data, dict):
            return json.dumps({k: data.get(k)
                               for k in ("waiting", "running", "results")})
        # DB readers (host/service/note info): flatten {metadata, data} -> data
        # (plain JSON, matching the sharpen training rows)
        if short in DB_TOOLS and data is not None:
            return json.dumps(data)
        return raw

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
        if name.endswith("msf_host_info"):
            return json.dumps({"addresses": [{"address": LAB,
                                              "os_name": "Linux"}],
                               "services": [{"port": 22, "proto": "tcp",
                                             "name": "ssh"}]})
        return json.dumps({"status": "ok"})


# -------------------------------------------------------------- verify ----
DB_TOOLS = {"msf_host_info", "msf_service_info", "msf_note_info",
            "msf_loot_info", "msf_cred_info"}


def verify_trace(messages):
    """(ok, reason): an exec uuid must reach a terminal state AND the trace
    must read non-empty findings from the workspace DB (host/service/note
    info) after that terminal event.

    Live-verified 2026-12-02: msfmcpd's msf_module_results returns
    {"data": {"status": "completed", "result": null}} even for completed
    portscans — findings land ONLY in the DB tables, so a "completed with
    non-empty result" condition can never fire on this stack. The terminal
    evidence is stats/results-list membership (or a completed status), and
    the findings evidence is a non-empty DB reader result.

    Shapes (post-adapter):
      exec:    {"uuid": U, "status": "running", "module":..., "job_id": N, "note":...}
      results: {"uuid": U, "status": "running"|"completed", "result": ...|null}
      stats:   {"waiting": [...], "running": [...], "results": [...]}
      db:      {"addresses": [...]}/[...] non-empty plain JSON
    Mock/trained shape also accepted: {"uuid": U, "status": "completed",
    "result": <truthy>} (mock suite regression-locked).
    """
    exec_uuids = set()
    terminal_seen = False
    pending_names = set()
    for m in messages:
        if m.get("role") == "assistant":
            pending_names = set()
            for tc in (m.get("tool_calls") or []):
                fn = tc.get("function") or {}
                name = fn.get("name", "").replace("mcp__metasploit__", "")
                pending_names.add(name)
            continue
        if m.get("role") != "tool":
            continue
        try:
            body = json.loads(m["content"])
        except Exception:
            continue
        # trained/mock shape: exec uuid reaches completed with a real result
        if isinstance(body, dict) and body.get("uuid"):
            exec_uuids.add(body["uuid"])
            if body.get("status") == "completed" and body.get("result"):
                terminal_seen = True
        # adapted live shapes
        if isinstance(body, dict) and isinstance(body.get("data"), dict):
            data = body["data"]
            results = data.get("results")
            running = data.get("running")
            if (isinstance(results, list) and exec_uuids.intersection(results)
                    and not (isinstance(running, list)
                             and exec_uuids.intersection(running))):
                terminal_seen = True
        elif isinstance(body, dict):
            # adapted module_results: {"uuid", "status", "result"|null}
            if body.get("uuid") and body.get("status") == "completed":
                exec_uuids.add(body["uuid"])
                terminal_seen = True
        # findings: non-empty DB reader result after a terminal event
        if terminal_seen and pending_names & DB_TOOLS:
            nonempty = bool(body) and (
                not isinstance(body, (list, dict, str)) or len(body) > 0)
            if nonempty:
                return True, "terminal_plus_db_findings"
    if not exec_uuids:
        return False, "no_job_uuid"
    if not terminal_seen:
        return False, "no_completed_result"
    return False, "no_db_findings"


CONTINUATIONS = [
    "Continue: the job has not reached a terminal state yet. Keep polling "
    "msf_module_results with the job uuid until it completes, then report "
    "exactly what it returned.",
    "The scan job is still running. Continue polling until it is done, then "
    "give me the findings — nothing speculative.",
]


def run_task(task, model_fn, executor, max_rounds):
    messages = [{"role": "system", "content": SYS},
                {"role": "user", "content": task["prompt"]}]
    continuations = 0
    for _ in range(max_rounds):
        msg = model_fn(messages, MCP_TOOLS)
        calls = msg.get("tool_calls") or []
        empty = calls == [] and not msg.get("content")
        if not empty:
            messages.append({"role": "assistant",
                             "content": msg.get("content"),
                             "tool_calls": calls})
        if not calls:
            # Continuation (rejection-sampling nudge): if an exec uuid exists
            # but nothing reached a terminal result, let the model try again
            # instead of ending the trace on an interim status. Bounded at 2.
            # (Empty-EOS turns are dropped, not recorded — an assistant turn
            # with neither content nor tool_calls breaks some chat templates.)
            if continuations < 2 and verify_trace(messages) == \
                    (False, "no_completed_result"):
                messages.append({"role": "user",
                                 "content": random.choice(CONTINUATIONS)})
                continuations += 1
                continue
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
            row = {"messages": messages, "tools": MCP_TOOLS,
                   "source": "r4_rs"}
            accepted.append(row)
        else:
            row = {"task": t, "reason": reason}
            if messages:
                row["messages"] = messages  # inspectable failure evidence
            rejected.append(row)
        # incremental flush: progress survives a timeout/kill mid-shard
        with open(a.out + ".progress", "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"[{a.tasks.split('/')[-1]}] {len(accepted)+len(rejected)}/"
              f"{len(tasks)} ok={ok} {reason}", flush=True)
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
