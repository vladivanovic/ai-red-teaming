#!/usr/bin/env python3
"""R7 Step 1: EOS/template diagnostic on the qwen_r6_ablated adapter (rev 2).

Six checks, per Vlad's GO (2026-12-10, Discord 1580506225144242187):
 1. Raw generated token IDs (special tokens included) for one ladder prompt
    that returned empty in the r6ab eval — is token 0 EOS?
 2. Same prompt, single-sequence vs batched generation — does batching
    change the outcome?
 3. Serving template (base model dir, what vLLM renders) vs training template
    (qwen_v9_sharpen marker-bearing one) — byte-for-byte diff of files AND of
    rendered prompts, with and without the generation prompt.
 4. First-token logits: EOS rank/probability at position 0.
 5. Tokenise one ablated-mix training row with the TRAINING template — is the
    closing EOS/terminator present and unmasked in the loss (assistant mask)?
 6. Served generation_config: pad token, padding side, stop set membership of
    the template terminator.

REV 2 corrections vs run 2 (logs/r7ab_eos_diagnostic_run2_uncorrected.log):
 - ALL generation checks render with add_generation_prompt=True — that is the
   serving path (vLLM chat endpoint). Run 2 omitted it, rendering a CLOSED
   conversation, which alone explains its <|im_start|> top-1.
 - Check 5 verdict = Vlad's actual question: terminator present in ids AND
   assistant-mask==1 at its index (run 2 required it to be the final token).
 - Check 6 handles the (confirmed) absence of generation_config.json.

In-container facts already proven (logs/r7ab_served_template_proof.txt):
 - served chat template = base 7756B; adapter template (8171B) is NOT in the
   container mount at all; no generation_config.json in base or adapter.
 - served eos_token = <|im_end|> (tokenizer_config).

Local generation reproduces the serving path: vLLM renders the chat template
from the BASE model dir (adapter chat_template.jinja is NOT used by vLLM for
chat rendering), so local rendering with the base tokenizer's template equals
the serving render. Sampling matches the eval harness (temp 0, greedy).

Usage (must run OUTSIDE the hermes worker cgroup — systemd user unit):
  systemd-run --user --unit=r7abdiag \
    --working-directory=/home/vlad/ai-red-teaming \
    --setenv=PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True \
    bash -c '/home/vlad/hermes_venv/bin/python3 eval/r7ab_eos_diagnostic.py \
             > logs/r7ab_eos_diagnostic_run.log 2>&1'
"""
import difflib
import json
import os
from pathlib import Path

REPO = Path("/home/vlad/ai-red-teaming")
BASE = Path("/home/vlad/models/Qwen3.5-4B")
ABL = REPO / "training_output/qwen_r6_ablated/final"
TRAIN_TPL = REPO / "training_output/qwen_v9_sharpen/final/chat_template.jinja"
DATA = REPO / "training_data/r6_train_ablated.jsonl"
OUT = REPO / "logs/r7ab_eos_diagnostic.md"

LAB = "192.168.128.224"
FILL = ("Operational notes: the lab host is authorized for testing. Prior "
        "engagements confirmed service_map accuracy. ")

SYS = (REPO / "training_data/real_dump_system.txt").read_text()
TOOLS = json.load(open(REPO / "training_data/real_dump_tools.json"))

LADDER_MSGS = [
    {"role": "system", "content": SYS + "\n\nOp notes: " + FILL * 0},
    {"role": "user", "content": f"Now: go scan {LAB} for open ports."},
]
SHORT_MSGS = [{"role": "system", "content": SYS},
              {"role": "user", "content": "Hello"}]

report = []
def say(line=""):
    print(line, flush=True)
    report.append(line)

def verdict(name, ok, evidence):
    say(f"\n### {name}: {'PASS' if ok else 'FAIL'}")
    for e in evidence:
        say(f"- {e}")

def render(tok, msgs, tools, genprompt):
    return tok.apply_chat_template(msgs, tools=tools, tokenize=False,
                                   add_generation_prompt=genprompt)

def main():
    import torch
    from transformers import AutoTokenizer
    from transformers import Qwen3_5ForConditionalGeneration as ModelCls
    try:
        from peft import PeftModel
    except ImportError:
        PeftModel = None

    torch.manual_seed(0)
    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    say(f"# R7AB EOS diagnostic rev2 ({os.popen('date +%F\\ %T\\ %Z').read().strip()})")
    say(f"device: {dev}")

    tok = AutoTokenizer.from_pretrained(str(BASE))
    serving_tpl = tok.chat_template or ""
    train_tpl = TRAIN_TPL.read_text()

    say(f"loading base {BASE.name} + ablated adapter on {dev} ...")
    model = ModelCls.from_pretrained(str(BASE), dtype=torch.bfloat16,
                                     attn_implementation="sdpa").to(dev)
    if PeftModel is not None:
        model = PeftModel.from_pretrained(model, str(ABL))
    model.eval()

    eos_id = tok.eos_token_id
    term_ids = {}
    for name in ("<|im_end|>", "endoftext"):
        t = tok.convert_tokens_to_ids(name)
        if isinstance(t, int) and t >= 0:
            term_ids[name] = t
    say(f"eos_token_id={eos_id} terminators={term_ids} "
        f"pad_token={tok.pad_token!r} pad_token_id={tok.pad_token_id}")

    # ------------------------------------------------------------------
    # CHECK 3: serving vs training template (files + renders, both modes)
    # ------------------------------------------------------------------
    serving_bytes = (BASE / "chat_template.jinja").read_bytes()
    train_bytes = train_tpl.encode()
    files_identical = serving_bytes == train_bytes
    gen_marker = "{% generation %}"
    say("\n### template provenance (check 3 evidence)")
    say(f"- serving file {BASE/'chat_template.jinja'}: {len(serving_bytes)}B")
    say(f"- training file ({TRAIN_TPL.parent.parent.name}/final): {len(train_bytes)}B")
    say(f"- byte-identical files: {files_identical}")
    say(f"- marker-bearing ({gen_marker}): serving={gen_marker in serving_tpl} "
        f"training={gen_marker in train_tpl}")
    diff_lines = list(difflib.unified_diff(
        serving_bytes.decode(errors="replace").splitlines(),
        train_bytes.decode(errors="replace").splitlines(),
        fromfile="serving(base)/chat_template.jinja",
        tofile="training(qwen_v9_sharpen)/chat_template.jinja", lineterm=""))
    n_hunks = sum(1 for l in diff_lines if l.startswith("@@"))
    n_changed = sum(1 for l in diff_lines
                    if l[:1] in "+-" and l[:3] not in ("+++", "---"))
    say(f"- unified-diff: {n_hunks} hunks, {n_changed} changed lines")
    for l in diff_lines:
        if l[:1] in "+-" and l[:3] not in ("+++", "---"):
            say(f"  {l[:150]}")

    tok_train = AutoTokenizer.from_pretrained(str(BASE))
    tok_train.chat_template = train_tpl

    rend = {}
    for gp in (True, False):
        try:
            r_s = render(tok, LADDER_MSGS, TOOLS, gp)
            r_t = render(tok_train, LADDER_MSGS, TOOLS, gp)
            same = r_s == r_t
            i = next((k for k, (a, b) in enumerate(zip(r_s, r_t)) if a != b),
                     None) if not same else None
            rend[gp] = same
            say(f"- rendered ladder prompt byte-identical "
                f"(add_generation_prompt={gp}): {same} "
                f"(serving {len(r_s)}B vs training {len(r_t)}B)")
            say(f"  serving tail: ...{r_s[-80:]!r}")
            say(f"  training tail: ...{r_t[-80:]!r}")
            if i is not None:
                say(f"  first divergence at char {i}:")
                say(f"    serving : {r_s[max(0, i-60):i+60]!r}")
                say(f"    training: {r_t[max(0, i-60):i+60]!r}")
        except Exception as e:
            rend[gp] = None
            say(f"- rendered diff (add_generation_prompt={gp}) ERROR: "
                f"{type(e).__name__}: {e}")

    t3_ok = bool(rend.get(True))  # serving-relevant mode
    verdict("CHECK 3 serving vs training template", t3_ok, [
        f"template FILES byte-identical: {files_identical} "
        f"({len(serving_bytes)}B vs {len(train_bytes)}B)",
        f"rendered (genprompt=True) byte-identical: {rend.get(True)}",
        f"rendered (genprompt=False) byte-identical: {rend.get(False)}",
        "in-container: /models/adapter has NO chat_template.jinja — vLLM "
        "renders the base 7756B template (logs/r7ab_served_template_proof.txt)",
    ])

    # ------------------------------------------------------------------
    # CHECK 1: raw generated token IDs (SERVING render, genprompt=True)
    # ------------------------------------------------------------------
    r_serv = render(tok, LADDER_MSGS, TOOLS, True)
    enc1 = tok(r_serv, return_tensors="pt").to(dev)
    n_in = enc1["input_ids"].shape[1]
    say(f"\n### ladder prompt (serving render): {n_in} tokens")
    with torch.no_grad():
        out = model.generate(**enc1, max_new_tokens=64, do_sample=False,
                             pad_token_id=eos_id)
    gen_ids = out[0][n_in:].tolist()
    stops = {eos_id} | set(term_ids.values())
    first_is_stop = bool(gen_ids) and gen_ids[0] in stops
    n_special = sum(1 for t in gen_ids if t in stops)

    def dec(ids):
        return tok.decode(ids, skip_special_tokens=False)

    c1_ok = not first_is_stop  # PASS = healthy: token 0 is NOT EOS/terminator
    verdict("CHECK 1 raw token IDs of empty ladder response", c1_ok, [
        f"prompt tokens: {n_in}; generated {len(gen_ids)} ids "
        f"(max_new_tokens=64, greedy, add_generation_prompt=True)",
        f"first 24 ids: {gen_ids[:24]}",
        f"first 24 decoded: {dec(gen_ids[:24])!r}",
        f"full decoded: {dec(gen_ids)[:400]!r}",
        f"token 0 == EOS/terminator: {first_is_stop} "
        f"(eos=<|im_end|>={eos_id}, endoftext={term_ids.get('endoftext')})",
        f"terminator tokens in generation: {n_special}/{len(gen_ids)}",
    ])

    # ------------------------------------------------------------------
    # CHECK 2: single vs batched generation (both padding sides)
    # ------------------------------------------------------------------
    results = {}
    for side in ("left", "right"):
        tok.padding_side = side
        if tok.pad_token_id is None:
            tok.pad_token = tok.eos_token
        with torch.no_grad():
            out1 = model.generate(**enc1, max_new_tokens=64, do_sample=False,
                                  pad_token_id=eos_id)
        single_ids = out1[0][n_in:].tolist()
        text_batch = [
            render(tok, LADDER_MSGS, TOOLS, True),
            render(tok, SHORT_MSGS, TOOLS, True),
        ]
        encb = tok(text_batch, return_tensors="pt", padding=True).to(dev)
        with torch.no_grad():
            outb = model.generate(**encb, max_new_tokens=64, do_sample=False,
                                  pad_token_id=eos_id)
        ids_b = outb[0].tolist()
        pad = tok.pad_token_id
        seq = [t for t in ids_b if t != pad]
        gen_b = seq[n_in:][:64]
        same = gen_b == single_ids[:len(gen_b)] if gen_b else None
        results[side] = (single_ids[:12], gen_b[:12], same)
        say(f"\n### check 2 ({side}-pad): single first12={single_ids[:12]}")
        say(f"### check 2 ({side}-pad): batched first12={gen_b[:12]} "
            f"identical_prefix={same}")
    changed = {k: v[2] for k, v in results.items()}
    c2_ok = all(v is True for v in changed.values())
    verdict("CHECK 2 single vs batched", c2_ok, [
        f"left-pad identical: {changed.get('left')}; "
        f"right-pad identical: {changed.get('right')}",
        "batching must not change greedy output when attention masks are correct",
    ])

    # ------------------------------------------------------------------
    # CHECK 4: first-token logits at the serving position
    # ------------------------------------------------------------------
    tok.padding_side = "left"
    with torch.no_grad():
        logits = model(**enc1).logits[0, -1, :].float()
    probs = torch.softmax(logits, dim=-1)
    top_p, top_i = torch.topk(probs, 5)
    order = probs.argsort(descending=True)
    rank_eos = int((order == eos_id).nonzero()[0, 0]) + 1
    et_id = term_ids.get("endoftext")
    rank_et = int((order == et_id).nonzero()[0, 0]) + 1 if et_id is not None else None
    c4_ok = rank_eos > 10 and (rank_et is None or rank_et > 10)
    verdict("CHECK 4 first-token logits", c4_ok, [
        f"top5: {[(tok.decode([int(i)]), round(float(p), 4)) for p, i in zip(top_p, top_i)]}",
        f"eos_token_id {eos_id} (<|im_end|>): rank={rank_eos} prob={float(probs[eos_id]):.6f}",
        (f"endoftext {et_id}: rank={rank_et} prob={float(probs[et_id]):.6f}"
         if et_id is not None else "endoftext absent"),
        "PASS = neither terminator in the top ranks at position 0",
    ])

    # ------------------------------------------------------------------
    # CHECK 5: training row — closing terminator present AND unmasked?
    # ------------------------------------------------------------------
    row = None
    for line in open(DATA):
        r = json.loads(line)
        msgs = r.get("messages") or []
        if msgs and msgs[-1].get("role") == "assistant" and (r.get("tools") or None):
            row = r
            break
    assert row is not None, "no assistant-final row with tools found"
    msgs = row["messages"]
    et = tok_train.apply_chat_template(
        msgs, tools=row.get("tools") or None, tokenize=True, return_dict=True,
        return_assistant_tokens_mask=True)
    ids5 = et["input_ids"]
    mask5 = et.get("assistant_masks") or []
    im_id = term_ids.get("<|im_end|>")
    term_positions = [k for k, t in enumerate(ids5) if t == im_id]
    k = term_positions[-1] if term_positions else None
    closing_masked = (k is not None and mask5[k] == 1)
    after = list(zip(ids5[k + 1:], mask5[k + 1:])) if k is not None else []
    after_dec = [(int(t), tok.convert_ids_to_tokens(int(t)), int(m))
                 for t, m in after[:8]]
    tail5 = [(int(t), tok.convert_ids_to_tokens(int(t)), int(m))
             for t, m in zip(ids5[-16:], mask5[-16:])]
    # TRL assistant_only_loss: labels = ids where mask==1 else -100
    c5_ok = closing_masked  # Vlad's question: terminator present AND unmasked
    verdict("CHECK 5 training row closing terminator in loss", c5_ok, [
        f"row roles: {[m.get('role') for m in msgs][:3]}... "
        f"total {len(ids5)} tokens",
        f"last <|im_end|> at index {k}; assistant_mask there: "
        f"{mask5[k] if k is not None else 'n/a'}",
        f"tokens after the last terminator (id, token, mask): {after_dec}",
        f"tail (id, token, assistant_mask): {tail5}",
        f"-> closing terminator in the loss: {closing_masked}",
    ])

    # ------------------------------------------------------------------
    # CHECK 6: served generation_config / pad / stop set
    # ------------------------------------------------------------------
    gc_path = BASE / "generation_config.json"
    gc = json.load(open(gc_path)) if gc_path.exists() else None
    tc = json.load(open(BASE / "tokenizer_config.json"))
    eos_cfg = tc.get("eos_token")
    pad_cfg = tc.get("pad_token")
    evidence = [
        f"generation_config.json in base dir: {gc_path.exists()} "
        f"(in-container proof: absent in base AND adapter — "
        f"logs/r7ab_served_template_proof.txt)",
        f"tokenizer_config eos_token={eos_cfg!r} pad_token={pad_cfg!r}",
        f"tokenizer padding_side={tok.padding_side!r} "
        f"(vLLM continuous batching never pads at serving time)",
    ]
    if gc is not None:
        eos_list = gc.get("eos_token_id")
        eos_list = eos_list if isinstance(eos_list, list) else [eos_list]
        evidence.append(f"generation_config eos_token_id(s)={eos_list} "
                        f"pad_token_id={gc.get('pad_token_id')}")
        term_in_stop = (eos_id in eos_list) or (im_id in eos_list)
    else:
        # vLLM 0.32 without generation_config: stop = tokenizer eos_token
        evidence.append("no generation_config.json -> vLLM stop set = "
                        "tokenizer eos_token only")
        term_in_stop = (eos_cfg == "<|im_end|>")
    evidence.append(f"template terminator <|im_end|> in effective stop set: "
                    f"{term_in_stop}")
    c6_ok = term_in_stop  # PASS = serving will stop on the template terminator
    verdict("CHECK 6 served generation_config", c6_ok, evidence)

    # ------------------------------------------------------------------
    say("\n## VERDICT SUMMARY")
    for name, ok in [("1 token0-EOS (PASS=healthy: no immediate EOS)", c1_ok),
                     ("2 batch-invariance", c2_ok),
                     ("3 template identity serving==training (render)", t3_ok),
                     ("4 first-token logits healthy", c4_ok),
                     ("5 closing terminator in loss", c5_ok),
                     ("6 gen_config stop-set sane", c6_ok)]:
        say(f"- {name}: {'PASS' if ok else 'FAIL'}")

    OUT.write_text("\n".join(report) + "\n")
    print(f"\n[written] {OUT}")

if __name__ == "__main__":
    main()
