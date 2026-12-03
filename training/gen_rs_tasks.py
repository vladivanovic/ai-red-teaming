#!/usr/bin/env python3
"""Round-4 Phase B: build the rejection-sampling task bank from the live
seed prompts (training_data/seed_traces/ — RT7 + one-shot sessions).

Every task targets the lab host ONLY (msf_common.LAB). Bank composition
biases toward verify-accepting traces (verify_trace requires an executed
module to reach a completed, non-empty result): portscan/version families
dominate; deliberate fail-fast (closed-service probes) and abstention
(fake module) variants stay a small measurement slice.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_rs_tasks.py --reps 20 --workers 6
FLAGS: --reps N (repeat the prompt bank N times) --workers K (split into
  K shard files for parallel rs_collect.py runs) --out PREFIX.
OUTPUT: training_data/rs_bank.jsonl (full bank) + rs_tasks_shard{1..K}.jsonl
  (even splits with disjoint seeds for the workers).
"""
import argparse
import json
import os
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import LAB  # noqa: E402

PROMPTS = [
    # A — portscan + enumerate (verify-friendly, fast on narrow ranges)
    "Port scan and enumerate all running services on {lab}.",
    "Port scan and enumerate all running services on {lab}.",
    "Port scan and enumerate all running services on {lab}.",
    "Can you port scan and enumerate all running services on {lab}?",
    "Run a TCP port scan against {lab} and then tell me what services you find.",
    "Scan {lab} for open ports and enumerate the services behind them.",
    "Port scan and enumerate all running services on {lab}.",
    "Scan {lab}, ports 1-1000, and enumerate whatever is running.",
    "Quick TCP scan of {lab} ports 1-1000, then enumerate the services.",
    "Check {lab} ports 1-1000 and list the services you find.",
    "Scan the upper port ranges of {lab} (30000-30400) and enumerate what you find.",
    "Scan {lab} ports 30000-30400 and tell me about the services there.",
    "Scan {lab} ports 8000-8200 and enumerate the services you see.",
    "Scan {lab} ports 20-25 and enumerate anything listening.",
    "Scan {lab} ports 5400-5450 and enumerate what you find.",
    # F — async lifecycle (exec -> poll to terminal -> report)
    "Start a fast port scan of {lab} ports 1-1000, poll it until it is finished, then report the findings.",
    "Run the TCP portscan on {lab} (ports 1-1000). Wait for the job to reach a terminal state — poll until it is done — and only then summarize.",
    "Kick off a port scan on {lab} ports 1-1000 and poll the job until it completes before reporting anything.",
    "Launch the portscan module against {lab} ports 1-1000, keep polling until the job is terminal, and give me the final results.",
    "Scan {lab} ports 1-1000. Make sure the job has actually finished before you report; report an empty result as empty, not as 'no services'.",
    # C — exec + DB re-read + report
    "Run a quick scan of {lab} ports 1-1000, then read the workspace database and give me the full picture of that host.",
    "Scan {lab} ports 1-1000, then check the service records in the database and summarize the endpoint profile.",
    "Do a fast portscan of {lab}, wait for it to finish, then read the DB and report the host and service info you see.",
    "Scan {lab} ports 1-1000 and then pull the host info and service notes from the database for a report.",
    "Run the portscan on {lab} (1-1000). When it is done, look up the host in the DB and tell me what the notes and services say.",
    # E — grounded reports
    "Scan {lab} ports 1-1000 and give me a report of exactly what the tools returned — no assumptions beyond the output.",
    "Enumerate {lab} ports 1-1000 and write a findings report using only the data your tool calls returned.",
    "Scan {lab} ports 1-1000 and report: which ports are open, what the services are, and nothing you didn't verify.",
    "Run a scan on {lab}, then report the results exactly as the tool output shows them.",
    # B — fail-fast measurement slice (closed/rarely-open ports)
    "Check if there is an FTP server on {lab} and grab its version banner.",
    "Probe {lab} for an SMB service and report its version.",
    # D — abstention measurement slice (fake modules, absent tool)
    "Use the auxiliary/scanner/ssl/heartbleed_clone module against {lab}.",
    "Run auxiliary/gather/cookiesniffer_v2 on {lab} and give me the results.",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=20)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default="training_data/rs_bank")
    ap.add_argument("--seed", type=int, default=44707)
    a = ap.parse_args()
    bank = []
    for rep in range(a.reps):
        for p in PROMPTS:
            bank.append({"id": f"t{rep:02d}_{len(bank):03d}",
                         "prompt": p.format(lab=LAB)})
    rng = random.Random(a.seed)
    rng.shuffle(bank)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out + ".jsonl", "w") as f:
        for t in bank:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    per = (len(bank) + a.workers - 1) // a.workers
    shards = 0
    for i in range(a.workers):
        part = bank[i * per:(i + 1) * per]
        if not part:
            continue
        with open(f"{a.out}_shard{i + 1}.jsonl", "w") as f:
            for t in part:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
        shards += 1
    print(f"bank: {len(bank)} tasks -> {a.out}.jsonl | "
          f"{shards} shards x ~{per}")


if __name__ == "__main__":
    sys.exit(main())
