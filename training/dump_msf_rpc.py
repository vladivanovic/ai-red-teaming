#!/usr/bin/env python3
"""Ground-truth MSF module dump via the msfmcpd MCP surface.

Why not dump_msf_metadata.py --transport mcp: its per-class search strategy
sends {"type": <class>} to msf_search_modules, which this msfmcpd build
rejects (no type param; query minLength=1; empty query returns nothing), so
every search comes back empty and the dump writes 0 modules. The console
transport is dead on this host (snap msfconsole removed; multi-line -x
evals only the first line).

This script enumerates instead by PREFIX searches (search matches fullname
prefixes: "auxiliary/scanner" -> 670 rows), paginating within the offset<=1000
cap and splitting into subfamilies when a class exceeds 1000 rows. Required
options come from msf_module_info (works for prefixed classes; the RPC's
payload module.info is broken -> payload required_options=[] which matches
the committed legacy dump's payload rows exactly). Row schema mirrors the
legacy dump: {name: refname, type: real class, required_options, services};
the r5_common._to_fullname load boundary reconstructs fullnames from
real-typed rows (the remedy its docstring prescribes for legacy dumps).

Usage:
  python3 training/dump_msf_rpc.py [--out training/msf_modules.json]
"""
import argparse
import json
import sys
import time
from collections import Counter
from importlib.util import spec_from_file_location, module_from_spec

HERE = __file__.rsplit("/", 1)[0]
_spec = spec_from_file_location("dump_msf_metadata", f"{HERE}/dump_msf_metadata.py")
assert _spec and _spec.loader, "cannot load committed dump module"
_dmp = module_from_spec(_spec)
_spec.loader.exec_module(_dmp)

LEGACY_PATH = f"{HERE}/msf_modules.json"  # legacy dump (6c961c7) for prefix derivation

CLASSES = ("auxiliary", "exploit", "post", "payload", "encoder", "nop", "evasion")
PAGE = 1000
PACE = 1.05          # msfmcpd hard-caps at 60 requests/min regardless of yaml
_last_call = [0.0]


def _pace():
    wait = PACE - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    _last_call[0] = time.time()


def _rpc(c, kind, *args):
    """Paced MCP call with rate-limit retry (limiter is unconditional 60/min)."""
    for attempt in range(7):
        _pace()
        try:
            return (c.tool if kind == "tool" else c.call)(*args)
        except Exception as e:
            if "Rate limit" in str(e) and attempt < 6:
                time.sleep(1.5)
                continue
            raise


def load_legacy_segments():
    """First segments of every legacy refname -> subfamily candidates."""
    try:
        with open(LEGACY_PATH) as f:
            legacy = json.load(f)
        segs = {m["name"].split("/")[0] for m in legacy["modules"] if m.get("name")}
        return sorted(segs), len(legacy["modules"])
    except Exception as e:
        print(f"WARN: no legacy dump for prefix derivation ({e}); "
              f"using hardcoded platform families")
        return sorted({"scanner", "admin", "gather", "dos", "fuzzers", "server",
                       "sniffer", "spoof", "vsploit", "analyze", "sqli", "client",
                       "crawler", "multi", "windows", "linux", "unix", "osx",
                       "solaris", "dialup", "mainframe", "irix", "hpux", "bsd",
                       "aix", "netware", "apple_ios", "android", "java", "php",
                       "python", "ruby", "cmd", "firefox", "hardware", "fileformat",
                       "networking", "cloud", "pdf", "parser", "voip", "bnat",
                       "freebsd", "bsdi", "openbsd", "qnx", "r", "tty", "nodejs",
                       "x86", "x64", "mipsbe", "mipsle", "ppc", "sparc",
                       "riscv32le", "riscv64le", "loongarch64", "aarch64",
                       "armle", "generic", "gedcom", "tftp"}), 0


def search_prefix(c, prefix):
    """All search rows whose fullname starts with prefix (paginated)."""
    rows, offset, total, fails = [], 0, 0, 0
    while True:
        raw = str(_rpc(c, "tool", "msf_search_modules",
                       {"query": prefix, "limit": PAGE, "offset": offset}) or "")
        try:
            j = json.loads(raw)
        except Exception:
            if "Rate limit" in raw:
                fails += 1
                if fails > 20:
                    print(f"  WARN giving up at {prefix} offset {offset} "
                          f"after 20 rate-limit retries")
                    break
                time.sleep(1.5)
                continue  # retry same offset, do not lose the page
            fails = 0
            print(f"  WARN parse fail at {prefix} offset {offset}: {raw[:120]!r}")
            break
        md = j.get("metadata", {})
        total = md.get("total_items", 0)
        got = md.get("returned_items", 0)
        for r in j.get("data", []):
            fn = r.get("fullname") or ""
            if fn.startswith(prefix):
                rows.append({"fullname": fn, "name": r.get("name"),
                             "rank": r.get("rank")})
        offset += got
        if not got or offset >= total or offset > 1000:
            break
    return rows, total


def enumerate_class(c, cls, seg_candidates):
    """Enumerate one class, splitting into subfamilies past the offset cap."""
    rows, total = search_prefix(c, f"{cls}/")
    if total <= PAGE:
        return rows, total
    # Split by second segment; union of segments from subsearches covers the tree.
    rows = []
    seen, covered = set(), 0
    for seg in seg_candidates:
        sub, subtotal = search_prefix(c, f"{cls}/{seg}/")
        if not sub:
            continue
        covered += subtotal
        for r in sub:
            if r["fullname"] not in seen:
                seen.add(r["fullname"])
                rows.append(r)
    if covered != total:
        print(f"  WARN {cls}: subfamily coverage {covered} != class total {total} "
              f"(missing families or overlaps)")
    return rows, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=f"{HERE}/msf_modules.json")
    ap.add_argument("--skip-options", action="store_true")
    ap.add_argument("--classes", default=",".join(CLASSES))
    a = ap.parse_args()
    classes = tuple(s for s in a.classes.split(",") if s)

    c = _dmp.McpClient("/home/vlad/ai-red-teaming/msfmcpd_gated.sh")
    listing = _rpc(c, "call", "tools/list", {})
    tools = listing.get("result", {}).get("tools", [])

    segs, legacy_n = load_legacy_segments()
    print(f"prefix candidates: {len(segs)} segments; legacy rows: {legacy_n}")

    modules, seen = [], set()
    for cls in classes:
        t0 = time.time()
        rows, total = enumerate_class(c, cls, segs)
        print(f"{cls}: {len(rows)} rows (search total {total}) "
              f"[{time.time() - t0:.0f}s]")
        for r in rows:
            fn = r["fullname"]
            if fn in seen:
                continue
            seen.add(fn)
            refname = fn.split("/", 1)[1]  # strip class prefix
            m = {"name": refname, "type": cls, "required_options": [],
                 "services": _dmp.services_of(refname)}
            if not a.skip_options and cls in ("auxiliary", "exploit", "post",
                                              "encoder", "evasion", "nop"):
                raw = _rpc(c, "tool", "msf_module_info",
                           {"type": cls, "name": refname})
                try:
                    info = json.loads(raw)
                    opts = info.get("required_options") or info.get("options") or []
                    if isinstance(opts, dict):
                        opts = [k for k, v in opts.items() if v]
                    if isinstance(opts, list):
                        m["required_options"] = [str(o) for o in opts]
                except Exception:
                    pass  # keep []
            modules.append(m)

    payload = {"modules": modules, "tools": tools,
               "source": "mcp:/home/vlad/ai-red-teaming/msfmcpd_gated.sh",
               "framework_version": None}
    with open(a.out, "w") as f:
        json.dump(payload, f, indent=1)
    print(f"wrote {len(modules)} modules, {len(tools)} tools -> {a.out}")
    print(Counter(m["type"] for m in modules))


if __name__ == "__main__":
    main()
