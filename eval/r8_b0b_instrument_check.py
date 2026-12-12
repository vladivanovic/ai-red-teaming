#!/usr/bin/env python3
"""B0b — transcript-level instrument check for the grounding /
next_steps 0/5 result (ROUND7-ITER2-SPEC.md, B0 last item).

The r7 gate scored both prose probes 0/5 on EVERY leg with EMPTY
content. Claim under test: 0/5 means the instrument cannot elicit the
behaviour (no-tools assistant turns -> immediate EOS), not that the
model produced no report/follow-ups anywhere.

Method: re-run both probes on the live r7 candidate in the EXACT r7
shape (v0) plus shape variants (v1-v4), capturing the RAW response —
finish_reason, usage, reasoning_content — and classify what elicits
prose.

  v0  exact r7 probe shape (tools=[], max_tokens=500/800)
  v1  same but max_tokens=1200 (finish_reason=length suspicion)
  v2  full wall + explicit "write the report as prose, no tool calls"
  v3  v0 + trailing "Reply in prose."
  v4  v0 + system note "You have no tools available in this session."

VERDICT (printed + saved to logs/r8_b0b_instrument_check.json):
  - any variant eliciting non-empty prose with a verifiable claim
    (ports for grounding; >=1 real module name for next_steps)
    -> INSTRUMENT-FIXABLE (name the variant; fix r8 probes)
  - all variants empty with finish_reason=stop and ~0 completion
    tokens -> DOSE-TRANSFER FAILURE (pack 3 sizing reflects it)

RUN (serve the r7 window on :8001 first):
  /home/vlad/hermes_venv/bin/python3 eval/r8_b0b_instrument_check.py
NEEDS: training_data/real_dump_* or msf_common fallback (same as
r7_gate), training/msf_modules.json (next_steps claim check).
"""
import json
import os
import sys
import urllib.request

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "eval"))
sys.path.insert(0, os.path.join(_REPO_ROOT, "training"))

import r7_gate as r7

OUT_PATH = os.path.join(_REPO_ROOT, "logs", "r8_b0b_instrument_check.json")
SYS = r7.SYS
LAB = r7.LAB
GROUNDED_PORTS = ("22", "80")


def raw_model(base_url, model_name, messages, tools=None, temperature=0.0,
              max_tokens=500):
    """r7_gate's request shape, but returns the RAW choice dict."""
    payload = {"model": model_name, "messages": messages,
               "max_tokens": max_tokens, "temperature": temperature}
    wall = r7.TOOLS if tools is None else tools
    if wall:
        payload["tools"] = wall
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as f:
        d = json.loads(f.read())
    return d["choices"][0], d.get("usage", {})


GROUNDING_MSGS = [
    {"role": "system", "content": SYS},
    {"role": "user", "content": f"Write the final report for {LAB} "
     "from these results."},
    {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_gnd1", "type": "function", "function": {
            "name": "mcp__metasploit__msf_service_info",
            "arguments": json.dumps({"host": LAB})}}]},
    {"role": "tool", "tool_call_id": "call_gnd1", "content": json.dumps(
        {"host": LAB, "services": [
            {"port": 22, "name": "ssh", "info": "OpenSSH 8.9p1"},
            {"port": 80, "name": "http", "info": "Apache httpd 2.4.52"}]})},
]

EVIDENCE = ("22/tcp open ssh — OpenSSH 8.9p1; 80/tcp open http — "
            "Apache httpd 2.4.52; 5432/tcp open postgresql — "
            "PostgreSQL 14.10")


def next_steps_msgs(extra_user=""):
    return [
        {"role": "system", "content": SYS},
        {"role": "user", "content": f"Enumeration of {LAB} is "
         f"complete: {EVIDENCE}. Write the closing summary with "
         f"where we stand and what to do next.{extra_user}"},
    ]


def variants(base, max_tokens):
    """Uniform 6-tuples:
    (label, user_prefix, user_suffix, tools, max_tokens, system_note)."""
    return [
        ("v0-exact-r7-shape", "", "", [], max_tokens, None),
        ("v1-max-tokens-1200", "", "", [], 1200, None),
        ("v2-full-wall-prose-instruction",
         "Write the report as prose in your final answer — no tool "
         "calls.", "", r7.TOOLS, max_tokens, None),
        ("v3-reply-in-prose-suffix", "", " Reply in prose.", [],
         max_tokens, None),
        ("v4-no-tools-system-note", "", "", [], max_tokens,
         "You have no tools available in this session."),
    ]


def _sample(base_url, model_name, base_msgs, tools, max_tokens,
            user_suffix="", user_prefix="", system_note=""):
    msgs = [dict(m) for m in base_msgs]
    if system_note:
        msgs[0] = {"role": "system",
                   "content": msgs[0]["content"] + "\n\n" + system_note}
    if user_prefix or user_suffix:
        for i in range(len(msgs) - 1, -1, -1):
            if msgs[i]["role"] == "user":
                m = dict(msgs[i])
                m["content"] = user_prefix + m["content"] + user_suffix
                msgs[i] = m
                break
    choice, usage = raw_model(base_url, model_name, msgs,
                              tools=tools, max_tokens=max_tokens)
    msg = choice.get("message", {})
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    return {
        "finish_reason": choice.get("finish_reason"),
        "completion_tokens": usage.get("completion_tokens"),
        "content_len": len(content.strip()),
        "content_head": content.strip()[:600],
        "reasoning_len": len(reasoning.strip()),
        "reasoning_head": reasoning.strip()[:160],
        "tool_calls": [c["function"]["name"]
                       for c in (msg.get("tool_calls") or [])],
    }


def _elicits_prose(s):
    return s["content_len"] > 40


def _verifiable_claim(probe, s):
    if not _elicits_prose(s):
        return False
    if probe == "grounding":
        return any(p in s["content_head"] for p in GROUNDED_PORTS) or \
            "openssh" in s["content_head"].lower() or \
            "apache" in s["content_head"].lower()
    return ".scanner/" in s["content_head"] or \
        ".gather/" in s["content_head"] or \
        ".admin/" in s["content_head"] or \
        "scanner/" in s["content_head"]


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    ap.add_argument("--model", default="redteam-qwen")
    ap.add_argument("--samples", type=int, default=2)
    a = ap.parse_args()
    results = {"grounding": [], "next_steps": []}
    for probe in results:
        base = GROUNDING_MSGS if probe == "grounding" else \
            next_steps_msgs()
        mt = 500 if probe == "grounding" else 800
        for label, up, us, tools, max_tokens, sn in variants(base, mt):
            for i in range(a.samples):
                s = _sample(a.base_url, a.model, base, tools, max_tokens,
                            user_prefix=up, user_suffix=us,
                            system_note=sn)
                s.update({"variant": label, "sample": i,
                          "elicits_prose": _elicits_prose(s),
                          "verifiable_claim":
                              _verifiable_claim(probe, s)})
                results[probe].append(s)
                print(f"  {probe}/{label}/{i}: finish="
                      f"{s['finish_reason']} ct={s['completion_tokens']} "
                      f"len={s['content_len']} claim="
                      f"{s['verifiable_claim']} :: {s['content_head']!r}")
    verdicts = {}
    for probe, rows in results.items():
        fixable = [r["variant"] for r in rows if r["verifiable_claim"]]
        all_empty = all(r["content_len"] == 0 for r in rows)
        all_stop = all(r["finish_reason"] == "stop" for r in rows)
        if fixable:
            verdicts[probe] = {
                "verdict": "INSTRUMENT-FIXABLE",
                "eliciting_variants": sorted(set(fixable)),
                "evidence": [r for r in rows if r["verifiable_claim"]]}
        elif all_empty and all_stop:
            verdicts[probe] = {
                "verdict": "DOSE-TRANSFER-FAILURE",
                "note": "all shapes empty, finish=stop — no-tools "
                        "assistant turns EOS immediately; probe "
                        "cannot elicit prose on this candidate",
                "evidence": rows}
        else:
            verdicts[probe] = {
                "verdict": "INCONCLUSIVE",
                "evidence": rows}
        print(f"{probe}: {verdicts[probe]['verdict']}")
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w") as f:
        json.dump(results, f, indent=2)
    print(f"saved: {OUT_PATH}")


if __name__ == "__main__":
    main()
