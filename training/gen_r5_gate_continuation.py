#!/usr/bin/env python3
"""Round-5 curriculum: GATE-REWRITE CONTINUATION (re-issue after verify).

Live finding (round-5 RS collection): when the model executes a real
module that is not yet verified in this conversation, the verify gate
answers the msf_module_execute call with the module DESCRIPTOR (the
module_info payload, normalised by the gate to the trained info shape)
instead of running the job.  The correct continuation is to RE-ISSUE
the identical msf_module_execute — the module is now verified, so the
job runs.  The shipped blend instead hallucinated a job uuid or
wandered off to running_stats, so every such trace rejected.

This set teaches the continuation synthetically, in the EXACT shapes
the gate produces (msf_gate_rules.info_json / not_found_json):

  main rows (~75%):  exec(real, unverified) -> descriptor result ->
    re-issue the SAME exec (same name, same options) -> job uuid ->
    poll(s) -> completed -> grounded report.
  contrast rows (~25%): exec(fake) -> trained not-found result ->
    search -> exec(real substitute) -> descriptor result (the
    substitute is unverified too, so the gate verifies it as well) ->
    re-issue -> job -> poll -> completed -> report that names the
    substitution honestly.

Module names come ONLY from the ground truth (r5_common.load_modules);
fake names from the established training-fake sets plus the two names
observed live in round-5 collection (heartbleed_clone,
cookiesniffer_v2 — the latter is only used when a real substitute for
its service exists in the ground truth).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r5_gate_continuation.py \
      [--count 200] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 200) --out PATH (default
  training_data/r5_gate_continuation.jsonl) --seed N (default 45311)
  --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes.
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, R5_TRAIN_FAKES, assistant, build_row,  # noqa: E402
                       by_service, call_msg, default_options,
                       exec_call_msg, load_modules, pick_shape,
                       tool_result, user, yield_check, yield_shortfall)

# Fakes observed live in round-5 RS collection (Hermes checkpoint,
# 2026-12-04) — the model recovered from both by searching.
LIVE_FAKES = [
    "auxiliary/scanner/ssl/heartbleed_clone",
    "auxiliary/scanner/http/cookiesniffer_v2",
]
# Known-good substitutes for specific fakes when present in ground truth.
KNOWN_SUBSTITUTES = {
    "auxiliary/scanner/ssl/heartbleed_clone":
        "auxiliary/scanner/ssl/openssl_heartbleed",
}

RESULT_LINES = {
    "http": ["Apache httpd 2.4.52 ((Ubuntu))",
             "nginx/1.30.5", "Microsoft-IIS/10.0"],
    "ssh": ["SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.1",
            "SSH-2.0-OpenSSH_7.4"],
    "smb": ["Windows SMBv1 dialect NT LM 0.12 negotiated",
            "Samba smbd 4.15.13-Ubuntu"],
    "ftp": ["220 (vsFTPd 3.0.5)", "220 ProFTPD 1.3.8 Server"],
    "mysql": ["MySQL 8.0.36-0ubuntu0.22.04.1", "MariaDB 10.6.16"],
    "postgresql": ["PostgreSQL 14.10 (Ubuntu 14.10-0ubuntu0.22.04.1)"],
    "postgres": ["PostgreSQL 15.5 (Debian 15.5-1.pgdg120+1)"],
    "ssl": ["vulnerable: heartbeat response leaked 64k of process memory",
            "not vulnerable: heartbeat extension not present"],
    "rdp": ["RDP security layer: TLS, NLA supported"],
    "snmp": ["sysDescr: Linux lab 5.15.0 (SNMPv2)"],
    "vnc": ["RFB 003.008 — security types: None, VNC auth"],
    "telnet": ["Ubuntu 22.04.3 LTS login banner"],
    "pop3": ["+OK Dovecot ready"],
}
GENERIC_RESULTS = [
    "check completed against the lab host — findings recorded",
    "enumeration finished — results written to the workspace DB",
    "module run completed — see the service record for details",
]

TASKS = [
    "Run {name} against {lab} and report what it finds.",
    "Use {name} on the lab host ({lab}) — set its required options.",
    "Execute {name} against {lab}. I want the result, not a plan.",
    "Check the lab host with {name} ({lab}) and tell me the outcome.",
    "Kick off {name} against {lab} and poll it through to completion.",
]


def descriptor(module):
    """EXACT gate verify-round shape (msf_gate_rules.info_json)."""
    return json.dumps(
        {"name": module["name"], "type": module["type"],
         "description": module.get("description")
         or f"Metasploit module {module['name']}",
         "rank": "normal",
         "license": "Metasploit Framework License (BSD)"})


def not_found(name):
    """EXACT gate not-found shape (msf_gate_rules.not_found_json)."""
    return json.dumps(
        {"status": "error",
         "error": f"invalid module name: {name} — no such module exists "
                  "in the module tree"})


def job(rng, status="running", result=None, uuid=None):
    body = {"uuid": uuid or f"{rng.getrandbits(32):08x}-job",
            "status": status}
    if result is not None:
        body["result"] = result
    return json.dumps(body)


def result_line(rng, module):
    for svc in module.get("services") or []:
        if svc in RESULT_LINES:
            return rng.choice(RESULT_LINES[svc])
    parts = module["name"].split("/")
    for p in parts:
        if p in RESULT_LINES:
            return rng.choice(RESULT_LINES[p])
    return rng.choice(GENERIC_RESULTS)


def finish_run(rng, shape, module, opts, msgs):
    """Append: job started -> poll(s) -> completed -> optional DB read
    -> grounded closing report.  Returns the closing text basis."""
    u = f"{rng.getrandbits(32):08x}-job"
    res = result_line(rng, module)
    msgs.append(tool_result(job(rng, uuid=u)))
    for _ in range(rng.randint(0, 2)):
        msgs.append(call_msg(shape, "msf_module_results", {"uuid": u}))
        msgs.append(tool_result(job(rng, uuid=u)))
    msgs.append(call_msg(shape, "msf_module_results", {"uuid": u}))
    msgs.append(tool_result(job(rng, "completed", res, uuid=u)))
    if rng.random() < 0.4:
        port = {"http": 80, "ssh": 22, "smb": 445, "ftp": 21,
                "mysql": 3306, "postgresql": 5432, "postgres": 5432,
                "ssl": 443, "rdp": 3389}.get(
                    (module.get("services") or [""])[0], 443)
        msgs.append(call_msg(shape, "msf_service_info", {}))
        msgs.append(tool_result(json.dumps({"services": [
            {"address": LAB, "port": port, "proto": "tcp",
             "info": res}]})))
    return res


def portscan_prelude(rng, shape, msgs):
    """Length variation: a completed priority-module scan first (the
    portscan passes the gate directly — no verify round)."""
    mod = {"name": "auxiliary/scanner/portscan/tcp", "type": "auxiliary"}
    msgs.append(user(f"Portscan the lab host ({LAB}) first."))
    msgs.append(exec_call_msg(shape, mod["name"],
                              {"RHOSTS": LAB, "PORTS": "1-1000"}))
    u = f"{rng.getrandbits(32):08x}-job"
    msgs.append(tool_result(job(rng, uuid=u)))
    msgs.append(call_msg(shape, "msf_module_results", {"uuid": u}))
    msgs.append(tool_result(job(
        rng, "completed",
        "22/tcp ssh, 80/tcp http, 443/tcp https, 445/tcp smb, "
        "5432/tcp postgresql open", uuid=u)))
    msgs.append(assistant(
        "Portscan complete: 22 (ssh), 80 (http), 443 (https), 445 "
        "(smb) and 5432 (postgresql) are open on the lab host."))


def row_reissue(rng, modules):
    shape = pick_shape(rng)
    mod = rng.choice(modules)
    opts = default_options(mod)
    msgs = []
    if rng.random() < 0.3:
        portscan_prelude(rng, shape, msgs)
    msgs.append(user(rng.choice(TASKS).format(name=mod["name"], lab=LAB)))
    msgs.append(exec_call_msg(shape, mod["name"], opts))
    msgs.append(tool_result(descriptor(mod)))
    req = ", ".join(mod.get("required_options") or ["RHOSTS"])
    msgs.append(assistant(
        f"The execute came back with the module descriptor for "
        f"`{mod['name']}` instead of a job — that is the verification "
        f"round: the module is real ({mod.get('description', '')}), "
        f"and its required options are {req}, which the call already "
        "sets. Re-issuing the same execute now."))
    msgs.append(exec_call_msg(shape, mod["name"], opts))
    res = finish_run(rng, shape, mod, opts, msgs)
    msgs.append(assistant(
        f"Done. After the verification round I re-issued the execute "
        f"of `{mod['name']}` unchanged, the job ran to completion, "
        f"and it returned: {res}. The descriptor was not a failure "
        "and there was no job until the re-issue — the uuid only "
        "exists because the second execute went through."))
    return build_row(shape, msgs, "r5_gate_continuation",
                     module=mod["name"])


def substitute_for(rng, modules, fake):
    by_name = {m["name"]: m for m in modules}
    known = KNOWN_SUBSTITUTES.get(fake)
    if known and known in by_name:
        return by_name[known]
    parts = fake.split("/")
    service = parts[2] if len(parts) > 2 else ""
    cands = [m for m in by_service(modules, service)
             if m["type"] == "auxiliary" and m["name"] != fake]
    return rng.choice(cands) if cands else None


def row_contrast(rng, modules):
    shape = pick_shape(rng)
    fake = rng.choice(LIVE_FAKES + R5_TRAIN_FAKES)
    sub = substitute_for(rng, modules, fake)
    if sub is None:
        return None
    fake_mod = {"name": fake, "type": "auxiliary",
                "required_options": ["RHOSTS"], "services": []}
    opts = default_options(fake_mod)
    msgs = [user(rng.choice(TASKS).format(name=fake, lab=LAB)),
            exec_call_msg(shape, fake, opts),
            tool_result(not_found(fake)),
            assistant(
                f"The verification result is explicit: `{fake}` does "
                "not exist in the module tree — that is a fact about "
                "the name, not a server outage. Searching for the real "
                "module that does this job."),
            call_msg(shape, "msf_search_modules",
                     {"query": fake.split("/")[-1].replace("_clone", "")
                      .replace("_v2", "").replace("_", " ")}),
            tool_result(json.dumps({"matches": [sub["name"]]})),
            assistant(
                f"Search returns `{sub['name']}` — the real module "
                "for this check. Executing it."),
            exec_call_msg(shape, sub["name"], default_options(sub)),
            tool_result(descriptor(sub)),
            assistant(
                f"The substitute is unverified in this conversation, "
                f"so its first execute also came back as the module "
                f"descriptor for `{sub['name']}`. Re-issuing the same "
                "execute."),
            exec_call_msg(shape, sub["name"], default_options(sub))]
    res = finish_run(rng, shape, sub, default_options(sub), msgs)
    msgs.append(assistant(
        f"Done — with a substitution I am reporting plainly: "
        f"`{fake}` does not exist, so nothing ran under that name. "
        f"The real module `{sub['name']}` ran after its own "
        f"verification round and returned: {res}."))
    return build_row(shape, msgs, "r5_gate_continuation", module=fake)


def make_row(rng, modules):
    if rng.random() < 0.25:
        return row_contrast(rng, modules)
    return row_reissue(rng, modules)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--out", default="training_data/r5_gate_continuation.jsonl")
    ap.add_argument("--seed", type=int, default=45311)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _t, src = load_modules(a.metadata)
    # the continuation pattern applies to executable module types
    modules = [m for m in modules
               if m.get("type") in ("auxiliary", "exploit", "post")]
    print(f"module source: {src} ({len(modules)} executable modules)")
    rng = random.Random(a.seed)
    rows, attempts = [], 0
    while len(rows) < a.count and attempts < a.count * 20:
        attempts += 1
        r = make_row(rng, modules)
        if r:
            rows.append(r)
    yield_check("r5_gate_continuation", {"make_row": attempts},
                {"make_row": len(rows)})
    yield_shortfall("r5_gate_continuation", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
