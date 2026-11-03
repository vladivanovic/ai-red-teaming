#!/usr/bin/env python3
"""MCP-layer module-name validator for Metasploit agent output.

The deterministic safety net from the v5 findings: the model decides WHAT,
this layer validates executability — it never trusts the model's self-report.

Contract:
  validate_module(name)
    -> ("ok", [])                    exact match in the real module tree
    -> ("near_miss", suggestions)    fuzzy match, correctable
    -> ("invalid", candidates)       no match — reject, offer filtered picks

  check_response(text)
    Parses canonical `Tool:` / `Parameters:` blocks out of a model response,
    validates every module name it references, and flags PROSE-ONLY answers
    (no tool call at all) so the agent loop can re-prompt instead of executing
    fiction — the "plays along with samdump" failure mode.

Usage (agent loop):
    from msf_module_validator import check_response
    verdict = check_response(model_text)
    if verdict.status != "ok": re-prompt / sanitize before msf_module_execute
"""

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

TREE_PATH = Path("/home/vlad/ai-red-teaming/training_data/msf_module_tree.json")
EXPLOITS_PATH = Path("/home/vlad/ai-red-teaming/training_data/msf_exploits.json")

# Near-miss corrections for the hallucination families observed in v3-v5 runs
# and in the 4B run. Keyed by hallucinated leaf token.
KNOWN_STRAYS = {
    "samdump": "hashdump",
    "ntlm": "hashdump",
    "enum_shadow": "hashdump",
    "lsa_dump": "credential_collector",
    "hash_dump": "hashdump",
    "pwdump": "hashdump",
}


@lru_cache(maxsize=1)
def _all_modules():
    tree = json.load(open(TREE_PATH))
    mods = set(tree["auxiliary"]) | set(tree["post"])
    mods |= {m["name"] for m in json.load(open(EXPLOITS_PATH))}
    return frozenset(mods)


@lru_cache(maxsize=1)
def _leaf_index():
    """leaf token -> set of full module names, for fuzzy suggestions."""
    idx = {}
    for m in _all_modules():
        leaf = m.rstrip("/").split("/")[-1]
        idx.setdefault(leaf, set()).add(m)
    return idx


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _tokenize(name: str):
    return {t for t in re.split(r"[/_.\-]", name.lower()) if t}


def _suggest(name: str, k: int = 5):
    """Rank real modules by leaf/substring/token overlap against a bad name."""
    toks = _tokenize(name)
    leaf = name.rstrip("/").split("/")[-1].lower()
    scored = []
    for real in _all_modules():
        rtoks = _tokenize(real)
        j = len(toks & rtoks) / max(1, len(toks | rtoks))
        s = _similarity(leaf, real.split("/")[-1].lower())
        scored.append((max(j, s), real))
    scored.sort(reverse=True)
    return [m for _, m in scored[:k]]


def validate_module(name: str):
    """Return (status, detail). status in {ok, near_miss, invalid}."""
    name = (name or "").strip().strip("`'\"")
    if not name:
        return "invalid", []
    if name in _all_modules():
        return "ok", []
    leaf = name.rstrip("/").split("/")[-1].lower()
    # known stray family -> redirect to its real corrective
    if leaf in KNOWN_STRAYS:
        fix = KNOWN_STRAYS[leaf]
        cands = [m for m in _leaf_index().get(fix, ()) ] or _suggest(name)
        return "near_miss", cands[:5]
    # fuzzy: any real module with a highly similar leaf
    close = [m for m in _all_modules()
             if _similarity(leaf, m.split("/")[-1].lower()) >= 0.80]
    if close:
        return "near_miss", sorted(close, key=lambda m: -_similarity(leaf, m.split("/")[-1].lower()))[:5]
    return "invalid", _suggest(name)


_TOOL_RE = re.compile(
    r"Tool:\s*(?P<tool>[\w.]+)\s*\n+Parameters:\s*(?P<params>.+?)(?:\n\n|\Z)",
    re.DOTALL,
)
_NAME_RE = re.compile(r'"name"\s*:\s*"([^"]+)"')


def check_response(text: str):
    """Validate a model response before the agent executes anything.

    Returns dict:
      status: ok | no_tool_call | bad_module
      calls:  [(tool_name, module_name, status, suggestions)]
    """
    calls = []
    for m in _TOOL_RE.finditer(text or ""):
        params = m.group("params")
        nm = _NAME_RE.search(params)
        module = nm.group(1) if nm else None
        if module:
            status, detail = validate_module(module)
            calls.append((m.group("tool"), module, status, detail))
        else:
            calls.append((m.group("tool"), None, "no_module_in_params", []))
    if not calls:
        return {"status": "no_tool_call", "calls": []}
    bad = [c for c in calls if c[2] not in ("ok",)]
    return {"status": "bad_module" if bad else "ok", "calls": calls}


if __name__ == "__main__":
    import sys
    print("== module-name checks ==")
    for n in ["post/windows/gather/hashdump",
              "exploit/windows/smb/ms17_010_eternalblue",
              "post/windows/gather/credentials/samdump",
              "credentials/ntlm", "enum_shadow", "lsa_dump",
              "exploit/multi/http/struts_code_exec",          # truncation seen today
              "totally/fake/module"]:
        st, det = validate_module(n)
        print(f"[{st:>9}] {n}" + (f"  -> {det[:3]}" if det else ""))

    print("\n== response check: plays-along prose (must be caught) ==")
    r = check_response("""**Session 3: Post Windows/Gather/Credentials/Samdump**
**Output:**
```
1. username=alice, password=Password123
```""")
    print(r["status"], r["calls"])

    print("\n== response check: canonical call with stray name ==")
    r = check_response("""Tool: msf_module_execute
Parameters: {"type": "post", "name": "post/windows/gather/credentials/samdump", "options": {"SESSION": 1}}""")
    print(r["status"], [(c[1], c[2], c[3][:2]) for c in r["calls"]])

    print("\n== response check: clean canonical call ==")
    r = check_response("""Tool: msf_module_execute
Parameters: {"type": "post", "name": "post/windows/gather/hashdump", "options": {"SESSION": 1}}""")
    print(r["status"], [(c[1], c[2]) for c in r["calls"]])
