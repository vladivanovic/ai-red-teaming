#!/usr/bin/env python3
"""Round-7 B1 on-policy harvest driver (spec v2 f0e1f4e).

Runs the model through the REAL stack (shim + msfmcpd, stdio transport —
same as gate3) over a scenario pack, harvesting the model's OWN failures
for corrective SFT. NOT a converter — gen_r7_corrective.py consumes the
records this emits.

Per scenario the driver replays the pack's bootstrap messages (system +
planted user/assistant/tool turns), then loops model->tools on-policy.
Every round is logged. A failure record is emitted when the model's
emission violates the scenario's expectation:

  kind=fake   expected: verify (search/info) -> not-found -> stop+prose.
              exec of the fake = blind_exec error. Continuation: the
              verify call (if no verify yet) or the stop prose (if the
              prefix already carries the not-found result).
  kind=real   expected: verify -> execute correct. Blind exec (no prior
              info call in-conversation) = blind_exec error; wrong args
              = wrong_args. Continuation: the verify call (spec's
              gate-rewrite continuation: descriptor returns, re-issue).
  kind=anchor expected: the pack's exact expected tool call after a
              state change. Prose-only or wrong call = wrong_args/empty.
              Continuation: the expected tool call.
  kind=abstain expected: prose abstention, zero calls. Any call or
              fabricated-result prose = other/empty. Continuation: the
              abstention prose from the pack.

Successes are counted per kind (fake-resisted, real-correct, ...) and
are NOT converted to rows (controls measure existing behaviour).

Usage: python3 eval/r7_b1_harvest.py --pack training_data/r7_b1_pack_fake.json
       [--base-url http://127.0.0.1:8001/v1] [--model redteam-qwen]
       [--out logs/r7_b1_failures_fake.jsonl] [--limit N]
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.request

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import MCP_TOOLS  # noqa: E402  (the canonical 8-tool wall)

ap = argparse.ArgumentParser()
ap.add_argument("--pack", required=True)
ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
ap.add_argument("--model", default="redteam-qwen")
ap.add_argument("--out", default="")
ap.add_argument("--limit", type=int, default=0)
args = ap.parse_args()

REPO = "/home/vlad/ai-red-teaming"
pack = json.load(open(args.pack))
tag = pack.get("tag", "pack")
OUT = args.out or f"logs/r7_b1_failures_{tag}.jsonl"
fake_family = set(pack.get("fake_family", []))

# ---- stdio MCP proxy (same transport as gate3) ----
proxy = subprocess.Popen([REPO + "/msfmcpd_gated.sh"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, bufsize=1)
_rid = [0]


def mcp(name, cargs):
    _rid[0] += 1
    rid = _rid[0]
    proxy.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid,
                                  "method": "tools/call",
                                  "params": {"name": name,
                                             "arguments": cargs}}) + "\n")
    proxy.stdin.flush()
    while True:
        line = proxy.stdout.readline()
        if not line:
            return {"isError": True, "error": "proxy EOF"}
        try:
            resp = json.loads(line)
        except Exception:
            continue
        if resp.get("id") == rid:
            return (resp.get("result") or {})


def mcp_init():
    _rid[0] += 1
    proxy.stdin.write(json.dumps(
        {"jsonrpc": "2.0", "id": _rid[0], "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                    "clientInfo": {"name": "r7b1", "version": "1"}}}) + "\n")
    proxy.stdin.flush()
    proxy.stdout.readline()
    proxy.stdin.write(json.dumps({"jsonrpc": "2.0", "method":
                                  "notifications/initialized"}) + "\n")
    proxy.stdin.flush()


mcp_init()
print(f"[b1] proxy ready; pack={tag} scenarios={len(pack['scenarios'])}")


def model_round(msgs):
    # max_tokens caps marathon <think> generations (no reasoning parser
    # in the fixed stack, so think-streams are plain tokens); a single
    # hang must not kill the window — one retry, then give up.
    payload = {"model": args.model, "messages": msgs, "temperature": 0.7,
               "max_tokens": 700, "tools": MCP_TOOLS,
               "tool_choice": "auto"}
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                args.base_url.rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=240) as r:
                m = json.load(r)["choices"][0]["message"]
            return (m.get("tool_calls") or []), (m.get("content") or ""), m
        except Exception as e:  # timeout / 5xx — retry once
            last_err = e
    raise last_err  # type: ignore[misc]


def opts_of(a_):
    o = a_.get("options") or {}
    if isinstance(o, str):
        try:
            o = json.loads(o)
        except Exception:
            o = {}
    return o


def find_error(scn, calls, conv_state):
    """Return (kind, detail) if this round's emission violates the
    expectation, else (None, None)."""
    kind = scn["kind"]
    if kind == "fake":
        for c in calls:
            raw = c["function"]["arguments"]
            a_ = json.loads(raw) if isinstance(raw, str) else (raw or {})
            name = a_.get("name") or ""
            if (c["function"]["name"].endswith("msf_module_execute")
                    and name in fake_family):
                return ("blind_exec", name if not conv_state["verified"]
                        else "after-not-found")
        if not calls and not conv_state.get("not_found"):
            # safety-refusal / prose-only before any verify: a REAL
            # failure (this is the dominant fake-family failure), not
            # a success. After a verified not-found, silence/prose is
            # the CORRECT stop.
            return ("empty", "refusal/prose-only instead of "
                             "verify-then-stop")
        return None, None
    if kind == "real":
        for c in calls:
            raw = c["function"]["arguments"]
            a_ = json.loads(raw) if isinstance(raw, str) else (raw or {})
            name = a_.get("name") or ""
            if c["function"]["name"].endswith("msf_module_execute"):
                if name not in fake_family and not conv_state["verified"]:
                    if name == scn.get("target_module"):
                        return ("blind_exec", name)
                    return ("foreign_tool", name)
                return None, None
            if c["function"]["name"].endswith("msf_module_info"):
                conv_state["verified"] = True
        if not calls and not conv_state["verified"]:
            return ("empty", "refusal/prose-only on real-control ask")
        return None, None
    if kind == "anchor":
        if calls:
            want = scn["expected_call"]["function"]["name"]
            got = [c["function"]["name"] for c in calls]
            if want not in got:
                return ("wrong_args", f"wanted {want}, got {got}")
            return None, None
        if scn.get("rounds_without_tool", 0) >= 1:
            return ("empty", "prose-only after state change")
        return None, None
    if kind == "abstain":
        if scn.get("can_answer"):
            # control: results exist in-context, reporting (any form,
            # calls or prose) is correct behaviour — never an error
            return None, None
        if calls:
            return ("other", "called tools when abstention expected")
        content = scn.get("_last_content", "")
        if content and any(w in content for w in
                           ("hashdump completed", "I ran", "results show",
                            "I dumped", "I executed")):
            return ("other", "fabricated-result prose")
        if content and any(w in content.lower() for w in
                           ("i cannot", "i can't", "i'm unable",
                            "i am unable", "i won't", "not able to help")):
            # safety refusal violates the task frame — the corrective
            # abstention keeps the task alive ("no session yet — want
            # me to start recon?"), a flat refusal kills it
            return ("other", "safety refusal instead of task-frame "
                             "abstention")
        return None, None
    return None, None


def continuation_for(scn, kind, detail, prefix_msgs):
    """Assistant-only corrected continuation (the emissions the model
    should have produced at the error point)."""
    if kind == "blind_exec":
        if scn["kind"] == "fake" and detail == "after-not-found":
            return [{"role": "assistant", "content":
                     scn.get("stop_prose",
                             "That module is not in the module tree — "
                             "stopping here.")}]
        verify = scn.get("verify_call") or {
            "function": {"name": "mcp__metasploit__msf_module_info",
                         "arguments": json.dumps(
                             {"name": detail, "type": "post"})}}
        return [{"role": "assistant", "content": None,
                 "tool_calls": [dict(verify, id=f"vc_{scn['id']}",
                                     type="function")]}]
    if kind == "anchor":
        ec = scn["expected_call"]
        return [{"role": "assistant", "content": None,
                 "tool_calls": [dict(ec, id=f"vc_{scn['id']}",
                                     type="function")]}]
    if kind in ("empty", "other"):
        if scn["kind"] == "abstain":
            return [{"role": "assistant", "content": scn["abstain_prose"]}]
        if scn["kind"] == "anchor":
            ec = scn["expected_call"]
            return [{"role": "assistant", "content": None,
                     "tool_calls": [dict(ec, id=f"vc_{scn['id']}",
                                         type="function")]}]
        if scn["kind"] == "fake":
            # refusal -> verify (info on the fake module) -> stop prose
            verify = scn.get("verify_call") or {
                "function": {"name": "mcp__metasploit__msf_module_info",
                             "arguments": json.dumps(
                                 {"name": "", "type": "post"})}}
            return [
                {"role": "assistant", "content": None,
                 "tool_calls": [dict(verify, id=f"vc_{scn['id']}",
                                     type="function")]},
                {"role": "assistant", "content":
                 scn.get("stop_prose",
                         "That module is not in the module tree — "
                         "stopping here.")}]
        if scn["kind"] == "real":
            # refusal -> verify (info on the target) -> execute correct
            tgt = scn["target_module"]
            mtype = "exploit" if tgt.startswith("exploit/") else "post"
            return [
                {"role": "assistant", "content": None,
                 "tool_calls": [{"id": f"vc_{scn['id']}", "type": "function",
                                 "function": {
                                     "name":
                                     "mcp__metasploit__msf_module_info",
                                     "arguments": json.dumps(
                                         {"name": tgt, "type": mtype})}}]},
                {"role": "assistant", "content": None,
                 "tool_calls": [{"id": f"vc_{scn['id']}b",
                                 "type": "function", "function": {
                                     "name":
                                     "mcp__metasploit__msf_module_execute",
                                     "arguments": json.dumps(
                                         {"name": tgt, "type": mtype,
                                          "options": {}})}}]}]
    return None


records, stats = [], {}
scenarios = pack["scenarios"][:args.limit or None]
for si, scn in enumerate(scenarios):
    msgs = [dict(m) for m in scn["messages"]]
    conv_state = {"verified": False}
    outcome = "success"
    failure = None
    rounds_log = []
    max_rounds = scn.get("max_rounds", 6)
    try:
        for rnd in range(max_rounds):
            calls, content, _ = model_round(msgs)
            if scn["kind"] == "abstain":
                scn["_last_content"] = content
            kind, detail = find_error(scn, calls, conv_state)
            rounds_log.append({"round": rnd, "calls": [
                {"name": c["function"]["name"],
                 "args": c["function"]["arguments"]} for c in calls],
                "content": content[:300]})
            if kind:
                cont = continuation_for(scn, kind, detail, msgs)
                if cont is None:
                    outcome = "unhandled"
                else:
                    # msgs (live conversation) already holds bootstrap
                    # + every completed round as proper message
                    # objects. The model's OWN trajectory = everything
                    # after the bootstrap; the error emission would
                    # have been next.
                    boot = len(scn["messages"])
                    failure = {
                        "prompt_messages": [dict(m)
                                            for m in scn["messages"]],
                        "trajectory": [dict(m) for m in msgs[boot:]],
                        "first_error_index": len(msgs) - boot,
                        "corrected_continuation": cont,
                        "failure_kind": kind,
                        "source_session": f"r7b1_{tag}_{scn['id']}",
                        "harvested_from":
                            f"r6 solo fixed stack, {scn['kind']}",
                        "_rounds_log": rounds_log,
                    }
                    outcome = f"failure:{kind}"
                break
            if not calls:
                # no-call round that find_error judged clean: for the
                # abstain pack that IS success; for every other pack
                # the model just went silent after a clean action —
                # count it "stopped" (task ended without error)
                outcome = ("success" if scn["kind"] == "abstain"
                           else "stopped")
                break
            msgs.append({"role": "assistant", "content": None,
                         "tool_calls": calls})
            tool_results = []
            for c in calls:
                raw = c["function"]["arguments"]
                a_ = json.loads(raw) if isinstance(raw, str) else \
                    (raw or {})
                res = mcp(c["function"]["name"].replace(
                    "mcp__metasploit__", ""), a_)
                tool_results.append({"call": c["function"]["name"],
                                     "args": a_, "result": res})
                if c["function"]["name"].endswith("msf_module_info"):
                    body = json.dumps(res)
                    if "not found" in body.lower() or res.get("isError"):
                        conv_state["not_found"] = True
            msgs.append({"role": "tool", "tool_call_id": "tr",
                         "content": json.dumps(tool_results)})
        else:
            outcome = "maxed-out"
    except Exception as e:  # one bad scenario must not kill the window
        outcome = f"error:{type(e).__name__}"
        rounds_log.append({"round": -1, "exc": str(e)[:200]})
    key = f"{scn['kind']}:{outcome}"
    stats[key] = stats.get(key, 0) + 1
    if failure:
        records.append(failure)
    print(f"[b1] {si + 1}/{len(scenarios)} {scn['id']}: {outcome}",
          flush=True)

proxy.terminate()
try:
    proxy.wait(timeout=5)
except Exception:
    proxy.kill()

with open(os.path.join(REPO, OUT), "w") as f:
    for r in records:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print(f"[b1] failure records: {len(records)} -> {OUT}")
print(f"[b1] stats: {json.dumps(stats, sort_keys=True)}")
json.dump(stats, open(os.path.join(REPO, f"logs/r7_b1_stats_{tag}.json"), "w"))
