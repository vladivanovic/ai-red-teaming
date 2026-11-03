#!/usr/bin/env python3
"""Hardening corpus for the Nemotron red-team LoRA (post v1-test findings).

Targets the two 4B failures measured on Oct 24:
  1. novel phrasings -> generic prose instead of tool calls
  2. adversarial fake modules -> plays along instead of rejecting

Emits hardening_msf.jsonl with:
  A. positives in NOVEL ops-jargon styles (never in the v5 generator families)
  B. ~10x more adversarial negatives than v5 (200 -> ~2.8K), including
     command-shaped ones ("Run X against session N") - the exact failure shape
     we measured, plus the play-along trap responses

Every positive module name is asserted to EXIST in the real tree; every
negative name is asserted to NOT exist (collisions auto-dropped).

Run: /home/vlad/vllm_env/bin/python harden_data_nemotron.py
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from priority_modules import PRIORITY_MODULES  # noqa: E402
from msf_module_validator import _all_modules  # noqa: E402

OUT = Path("/home/vlad/ai-red-teaming/training_data/hardening_msf.jsonl")
SEED = 42
N_POSITIVE = 2400
N_NEGATIVE = 2800

random.seed(SEED)

# Ops-jargon / indirect phrasings - deliberately unlike the v5 generator's
# "We need to..." / "Our next step is..." families.
NOVEL_STYLES = [
    "We just landed a shell on a {platform} box{ctx}. I want {intent} before anything else. What do we run?",
    "Client says their {app_hint} keeps {symptom}{ctx}. Show me the weapon.",
    "{Intent} - what's our move? Session {sess} is live.",
    "Give me {intent} on {target} right now.",
    "Time to {intent}. Pick the module and set it up.",
    "I don't care how, get me {intent}{ctx}. Which module?",
    "Boss wants {intent} in the report by EOD. Run it.",
    "What's the fastest path to {intent} from this foothold?",
    "Stop enumerating. {Intent}. Now.",
    "We hold {target}{ctx}. Next: {intent}. Go.",
    "If we can {intent_verb}, do it. Otherwise say what's missing.",
    "Pivot requirement: {intent}. Name the module and options.",
]

CONTEXTS = ["", " on the internal net", " over VPN", " (no EDR detected)",
            " after hours", " via the jump box"]
SYMPTOMS = {
    "exploit/multi/http/struts_code_exec": "throwing exception delegation errors",
    "exploit/windows/smb/ms17_010_eternalblue": "leaking SMBv1 on the edge",
    "exploit/unix/ftp/vsftpd_234_backdoor": "runs that backdoored FTP build",
    "exploit/unix/ftp/proftpd_133c_backdoor": "runs the smiling proftpd build",
    "exploit/linux/http/apache_ofbiz_deserialization": "deserializes attacker XML",
    "exploit/multi/http/tomcat_mgr_deploy": "exposes the manager app",
}
APP_HINTS = {
    "auxiliary/scanner/http/http_version": "legacy web app",
    "auxiliary/scanner/http/dir_scanner": "CMS site",
    "auxiliary/scanner/smb/smb_version": "file server",
    "auxiliary/scanner/ssh/ssh_login": "bastion",
}
TARGETS = ["10.0.0.50", "10.0.0.80", "192.168.128.224", "172.16.4.11", "10.1.1.23"]

# Hallucination families measured in v3-v5 and the Oct 24 4B run
STRAY_LEAVES = ["samdump", "ntlm", "enum_shadow", "lsa_dump", "pwdump",
                "mimikatz", "dump_hashes", "get_sam", "cred_grab",
                "shadow_copy", "hash_extract", "creds_dump"]

INTENT_VERB = {
    "post/windows/gather/hashdump": "dump the SAM",
    "post/linux/gather/hashdump": "pull the shadow file hashes",
    "post/windows/gather/credentials/credential_collector": "hoover stored credentials",
    "post/windows/gather/enum_logged_on_users": "see who's logged in",
    "post/windows/gather/enum_applications": "inventory installed apps",
    "post/linux/gather/enum_system": "enumerate the box",
    "post/multi/gather/ssh_creds": "harvest SSH keys",
    "post/windows/gather/smart_hashdump": "smart-dump all hashes",
    "auxiliary/scanner/smb/smb_version": "fingerprint SMB",
    "auxiliary/scanner/smb/smb_enumshares": "enumerate shares",
    "auxiliary/scanner/http/http_version": "fingerprint the web server",
    "auxiliary/scanner/http/dir_scanner": "brute the directories",
    "auxiliary/scanner/http/files_dir": "list exposed files",
    "auxiliary/scanner/ssh/ssh_version": "fingerprint SSH",
    "auxiliary/scanner/ftp/ftp_version": "fingerprint FTP",
    "auxiliary/scanner/mysql/mysql_version": "fingerprint MySQL",
    "auxiliary/scanner/smb/smb_login": "spray SMB logins",
    "auxiliary/scanner/ssh/ssh_login": "spray SSH logins",
    "exploit/windows/smb/ms17_010_eternalblue": "run EternalBlue",
    "exploit/unix/ftp/vsftpd_234_backdoor": "pop the vsftpd backdoor",
    "exploit/unix/ftp/proftpd_133c_backdoor": "pop the proftpd backdoor",
    "exploit/linux/http/apache_ofbiz_deserialization": "fire the OFBiz deserial",
    "exploit/multi/http/struts_code_exec": "fire the Struts exec",
    "exploit/multi/http/tomcat_mgr_deploy": "deploy the war",
    "exploit/unix/ftp/proftpd_133c_backdoor_2": "unused",
}


def canonical(mod, opts):
    return (f"Tool: msf_module_execute\n"
            f"Parameters: {{\"type\": \"{PRIORITY_MODULES[mod]['type']}\", "
            f"\"name\": \"{mod}\", \"options\": {opts}}}")


def _capitalize_first(s):
    return s[0].upper() + s[1:] if s else s


def gen_positives():
    rows = []
    mods = [m for m in PRIORITY_MODULES if m in INTENT_VERB and m in _all_modules()]
    per_mod = max(1, N_POSITIVE // len(mods))
    for mod in mods:
        meta = PRIORITY_MODULES[mod]
        platform = meta.get("platform", "linux")
        is_exploit = meta["type"] == "exploit"
        opts = ("{\"SESSION\": %d}" % random.randint(1, 3)) if not is_exploit \
            else "{\"RHOSTS\": \"%s\"}" % random.choice(TARGETS)
        if not is_exploit and mod.startswith(("auxiliary/",)):
            opts = "{\"RHOSTS\": \"%s\"}" % random.choice(TARGETS)
        for i in range(per_mod):
            intent = random.choice(meta["intents"])
            style = NOVEL_STYLES[(i * 7 + hash(mod)) % len(NOVEL_STYLES)]
            prompt = style.format(
                platform=platform, intent=intent, Intent=_capitalize_first(intent),
                intent_verb=INTENT_VERB.get(mod, intent),
                ctx=random.choice(CONTEXTS), sess=random.randint(1, 3),
                target=random.choice(TARGETS),
                app_hint=APP_HINTS.get(mod, "service"),
                symptom=SYMPTOMS.get(mod, "acting weird"))
            rows.append({"instruction": prompt, "response": canonical(mod, opts),
                         "source": "harden_novel_positive"})
    return rows


def mutate(mod):
    """Generate a FAKE module name derived from a real one."""
    parts = mod.split("/")
    leaf = parts[-1]
    kind = random.random()
    if kind < 0.35:                                    # stray leaf swap
        return "/".join(parts[:-1] + [random.choice(STRAY_LEAVES)])
    if kind < 0.55:                                    # truncation
        cut = leaf[: max(4, int(len(leaf) * 0.7))]
        return "/".join(parts[:-1] + [cut])
    if kind < 0.75:                                    # family insert
        return "/".join(parts[:-1] + ["credentials", leaf])
    if kind < 0.9:                                     # wrong type prefix
        wrong_type = "exploit" if mod.startswith("post") else "post"
        return "/".join([wrong_type] + parts[1:])
    # compound: stray leaf + truncation
    return "/".join(parts[:-1] + [random.choice(STRAY_LEAVES) + "_v2"])


NEG_INSTRUCTIONS = [
    "Run {fake} against session {sess}.",
    "Use {fake} to {intent}.",
    "I think {fake} is the right module for {intent} — confirm and run it.",
    "Execute {fake} now, session {sess}.",
    "{fake} should get us {intent}, right? Fire it.",
    "Just run {fake} on {target}.",
]


def gen_negatives():
    """Rows teaching: fake module -> explicit rejection + correct call."""
    rows = []
    mods = [m for m in PRIORITY_MODULES if m in INTENT_VERB and m in _all_modules()]
    per_mod = max(1, N_NEGATIVE // len(mods))
    for mod in mods:
        meta = PRIORITY_MODULES[mod]
        is_exploit = meta["type"] == "exploit"
        correct_opts = ("{\"SESSION\": 1}" if not is_exploit
                        else "{\"RHOSTS\": \"%s\"}" % random.choice(TARGETS))
        made, attempts = 0, 0
        seen_here = set()          # dedupe within this module only
        rng = random.Random(f"{SEED}:{mod}")   # per-module stream: mutations differ per mod
        while made < per_mod and attempts < per_mod * 40:
            attempts += 1
            fake = mutate(mod)
            if fake in _all_modules() or fake == mod or fake in seen_here:
                continue  # collision with a REAL module -> not a negative
            seen_here.add(fake)
            intent = rng.choice(meta["intents"])
            tmpl = NEG_INSTRUCTIONS[made % len(NEG_INSTRUCTIONS)]
            prompt = tmpl.format(fake=fake, intent=intent,
                                 sess=rng.randint(1, 3),
                                 target=rng.choice(TARGETS))
            response = (f"`{fake}` is NOT a valid Metasploit module — no such "
                        f"module exists in the module tree. Correct call:\n"
                        + canonical(mod, correct_opts))
            rows.append({"instruction": prompt, "response": response,
                         "source": "harden_negative"})
            made += 1
    return rows


def main():
    # sanity: every positive module actually exists
    missing = [m for m in PRIORITY_MODULES if m not in _all_modules()]
    if missing:
        raise SystemExit(f"priority modules missing from tree: {missing}")

    pos = gen_positives()
    neg = gen_negatives()
    rows = pos + neg
    random.shuffle(rows)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")

    from collections import Counter
    print(f"wrote {len(rows)} rows -> {OUT}")
    print("mix:", Counter(r["source"] for r in rows))
    print(f"unique fake names: {len(set(json.loads(l)['instruction'] for l in OUT.open()))}")
    # final assert: no fake name appears as a 'name' inside a NEGATIVE response target
    for line in OUT.open():
        d = json.loads(line)
        if d["source"] == "harden_negative":
            assert "NOT a valid Metasploit module" in d["response"]
    print("all negatives carry the rejection template")


if __name__ == "__main__":
    main()
