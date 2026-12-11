#!/usr/bin/env python3
"""
v9 trainer: LoRA fine-tune of Qwen/Qwen3.5-4B for the Metasploit MCP agent.

Implements the configuration from Max's research review (2026-11-03, accepted
by Vlad; see v9_mix_spec.md "Amendments 2026-11-03" and
~/workspace/research_notes/qwen35-lora-agentic-redteam-data-20261103-1152).

Key points, all deliberate:
  * Base loaded as Qwen3_5ForConditionalGeneration in bf16, vision tower
    EXCLUDED from LoRA (text-only agent).
  * LoRA targets include the Gated DeltaNet projections
    (in_proj_qkv / in_proj_z / out_proj). The stock q/k/v/o recipe silently
    skips all 24 GDN layers on this hybrid arch — after wrapping, this script
    prints the wrapped `linear_attn` modules and ABORTS if none were wrapped
    (override with --allow-missing-gdn, don't).
  * assistant_only_loss=True. This only works if the chat template used at
    train time carries {% generation %} markers; Qwen's *published* template
    does NOT, and TRL then silently trains on the full sequence (teaching the
    model to fabricate tool results). GATE: run --audit-masks first, against
    the exact template the trainer will use (TRL >= 1.5.0 ships a
    marker-bearing Qwen3.5 training template; --chat-template-file lets the
    audit check any template file). Do not launch on a failed audit.
  * Liger fused cross-entropy ON (248K vocab x 32K tokens is ~16 GB of bf16
    logits per row without it). Packing OFF (unverified for GDN recurrent
    state); group_by_length instead. Rows > 32768 tokens are dropped by
    prep_v9_data.py, never truncated.
  * LR 1e-4 cosine, warmup_ratio 0.03, 2 epochs, bs 1 x ga 8,
    adamw_torch_fused, checkpoints every --save-steps (default 80, matching
    the established cadence), keep 3, --resume supported.

Data: JSONL rows {"messages": [...], "tools": [...]} built by prep_v9_data.py.

Run on the Orin (hermes_venv):
  cd /home/vlad/ai-red-teaming
  /home/vlad/hermes_venv/bin/python3 prep_v9_data.py \
      --tool-calling training_data/nemotron-agentic-v4/data/tool_calling.jsonl \
      --domain training_data/<domain_rows>.jsonl
  /home/vlad/hermes_venv/bin/python3 train_qwen35_v9.py --audit-masks 8
  screen -dmS train_v9 /home/vlad/hermes_venv/bin/python3 train_qwen35_v9.py \
      --eval-data training_data/v9_dev_eval.jsonl
RUN:
  cd /home/vlad/ai-red-teaming && sudo scripts/drop_cache.sh
  env -u PYTHONPATH /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py
FLAGS: --model REPO --revision REV --data PATH --eval-data PATH (defaults in
  code; output -> training_output/qwen_v9). Auto-resumes from the newest
  checkpoint.
NEEDS: training_data/v9_train.jsonl built by training/prep_data.py; ~24 h on a
  clean box; run inside screen/systemd-run, never Hermes background tracking.
"""

import argparse
import json
import os
import sys

DEFAULT_MODEL = "/home/vlad/models/Qwen3.5-4B"
HUB_MODEL = "Qwen/Qwen3.5-4B"
DEFAULT_REVISION = "851bf6e806ef"  # HF main sha recorded 2026-10-28 / 2026-11-03
DEFAULT_DATA = "training_data/v9_train.jsonl"
DEFAULT_OUTPUT = "training_output/qwen_v9"

LORA_TARGETS = [
    "q_proj", "k_proj", "v_proj", "o_proj",          # full-attention layers
    "gate_proj", "up_proj", "down_proj",             # MLP
    "in_proj_qkv", "in_proj_z", "out_proj",          # Gated DeltaNet (linear_attn)
]
LORA_TARGETS_GDN_BA = ["in_proj_b", "in_proj_a"]     # opt-in via --gdn-ba
VISION_EXCLUDE = r".*visual.*|.*vision_tower.*|.*multi_modal_projector.*"


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="v9 LoRA trainer for Qwen3.5-4B (Metasploit MCP agent). "
                    "Run --audit-masks first; it is a launch gate.")
    p.add_argument("--model", default=DEFAULT_MODEL,
                   help="Local model dir or HF hub id (default: %(default)s). "
                        "Hub loads are pinned with --revision.")
    p.add_argument("--revision", default=DEFAULT_REVISION,
                   help="HF revision sha for hub loads (default: %(default)s). "
                        "Ignored for local dirs.")
    p.add_argument("--data", default=DEFAULT_DATA,
                   help="Train JSONL, rows {messages, tools} (default: %(default)s)")
    p.add_argument("--eval-data", default=None,
                   help="Optional held-out JSONL (e.g. training_data/v9_dev_eval.jsonl); "
                        "enables eval_strategy=steps when given.")
    p.add_argument("--output-dir", default=DEFAULT_OUTPUT)
    p.add_argument("--audit-masks", type=int, default=0, metavar="N",
                   help="Audit mode: inspect the assistant-token mask on the first N "
                        "data rows and exit. Exit 0 = mask sane, exit 2 = silent "
                        "full-loss failure signature. No training happens.")
    p.add_argument("--chat-template-file", default=None,
                   help="Audit mode: read the chat template from this jinja file "
                        "instead of the tokenizer's (e.g. TRL's Qwen3.5 training "
                        "template) so the audit tests the template training will use.")
    p.add_argument("--epochs", type=float, default=2.0)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--grad-accum", type=int, default=8)
    p.add_argument("--save-steps", type=int, default=80)
    p.add_argument("--warmup-steps", type=int, default=160,
                   help="Absolute warmup steps (warmup_ratio is not accepted by "
                        "TRL 1.15's SFTConfig). Size to the run: ~3-5%% of total.")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--gdn-ba", action="store_true",
                   help="Also target in_proj_b / in_proj_a on the GDN layers.")
    p.add_argument("--allow-missing-gdn", action="store_true",
                   help="Do not abort if no linear_attn module got LoRA-wrapped "
                        "(NOT recommended; exists only for debugging).")
    p.add_argument("--resume", action="store_true",
                   help="Resume from the last checkpoint in --output-dir.")
    p.add_argument("--init-adapter", default=None,
                   help="Initialize the fresh LoRA with a prior adapter's "
                        "learned weights (continued training, same base).")
    return p.parse_args(argv)


def resolve_model_source(args):
    """Return (source, revision). Local dirs ignore the revision pin."""
    if os.path.isdir(args.model):
        return args.model, None
    return args.model, args.revision


# --------------------------------------------------------------------------
# Audit mode: verify assistant-only loss masking actually masks.
# --------------------------------------------------------------------------

def _first_rows(path, n):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
            if len(rows) >= n:
                break
    return rows


def _normalized_messages(messages):
    """Copy messages with string tool_call arguments parsed to dicts.

    Matches prep_v9_data.py's output normalization (the Qwen3.5 template
    iterates `arguments|items` and crashes on JSON-string arguments), so the
    audit renders what training will actually see.
    """
    out = json.loads(json.dumps(messages))
    for m in out:
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function", tc)
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                try:
                    parsed = json.loads(fn["arguments"])
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    fn["arguments"] = parsed
    return out


def run_audit(args):
    from transformers import AutoTokenizer

    src, rev = resolve_model_source(args)
    tok_kwargs = {}
    if rev:
        tok_kwargs["revision"] = rev
    tok = AutoTokenizer.from_pretrained(src, **tok_kwargs)
    if args.chat_template_file:
        with open(args.chat_template_file) as f:
            tok.chat_template = f.read()
        print(f"[audit] using chat template from {args.chat_template_file}")
    template = tok.chat_template or ""
    print(f"[audit] model source: {src} (revision={rev})")
    print(f"[audit] template contains '{{% generation %}}' markers: "
          f"{'{% generation %}' in template}")

    rows = _first_rows(args.data, args.audit_masks)
    if not rows:
        print("[audit] FAIL: no rows read from", args.data)
        return 2

    failures = 0
    for i, row in enumerate(rows):
        messages = _normalized_messages(row["messages"])
        tools = row.get("tools") or None
        roles = [m.get("role") for m in messages]
        has_tool = "tool" in roles
        has_asst = "assistant" in roles
        try:
            enc = tok.apply_chat_template(
                messages, tools=tools, tokenize=True, return_dict=True,
                return_assistant_tokens_mask=True)
        except Exception as e:  # template without generation markers lands here
            failures += 1
            print(f"[audit] row {i}: RENDER ERROR ({type(e).__name__}: {e}) "
                  f"roles={roles}")
            continue
        ids = enc["input_ids"]
        mask = enc.get("assistant_masks")
        if mask is None:
            failures += 1
            print(f"[audit] row {i}: NO assistant_masks returned roles={roles}")
            continue
        total = len(ids)
        unmasked = int(sum(mask))
        pct = 100.0 * unmasked / total if total else 0.0
        span = ""
        if unmasked:
            start = mask.index(1)
            end = start
            while end + 1 < total and mask[end + 1] == 1:
                end += 1
            span = tok.decode(ids[start:end + 1])[:240].replace("\n", "\\n")
        suspect = has_tool and has_asst and (pct > 99.5 or pct == 0.0)
        if suspect:
            failures += 1
        print(f"[audit] row {i}: tokens={total} unmasked={unmasked} ({pct:.1f}%) "
              f"roles={roles}{'  <-- SUSPECT' if suspect else ''}")
        if span:
            print(f"[audit]        first unmasked span: {span!r}")

    if failures:
        print("=" * 72)
        print("[audit] *** FAIL — assistant-only loss masking is NOT working. ***")
        print("[audit] This is the silent failure: training would run on the full")
        print("[audit] sequence (tool results included) and teach the model to")
        print("[audit] fabricate tool outputs. Likely cause: the chat template")
        print("[audit] lacks {% generation %} markers. Use the marker-bearing")
        print("[audit] Qwen3.5 training template (TRL >= 1.5.0) and re-audit")
        print("[audit] with --chat-template-file before launching. DO NOT TRAIN.")
        print("=" * 72)
        return 2
    print("[audit] PASS: assistant masks look sane on all audited rows.")
    return 0


# --------------------------------------------------------------------------
# Training
# --------------------------------------------------------------------------

def _adapter_key_check(adapter_dir):
    """Light post-save guard: does the saved adapter contain linear_attn keys?"""
    path = os.path.join(adapter_dir, "adapter_model.safetensors")
    if not os.path.exists(path):
        print(f"[check] no adapter_model.safetensors in {adapter_dir}; skipped")
        return
    try:
        with open(path, "rb") as f:
            header_len = int.from_bytes(f.read(8), "little")
            header = json.loads(f.read(header_len))
        keys = [k for k in header if k != "__metadata__"]
        gdn = [k for k in keys if "linear_attn" in k]
        print(f"[check] saved adapter: {len(keys)} tensors, "
              f"{len(gdn)} linear_attn tensors "
              f"({'PASS' if gdn else '*** FAIL: GDN NOT TRAINED ***'})")
    except Exception as e:
        print(f"[check] adapter key check skipped ({type(e).__name__}: {e})")


def run_train(args):
    import torch
    from datasets import load_dataset
    from peft import LoraConfig, get_peft_model
    from peft.tuners.lora import LoraLayer
    from transformers import AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    try:
        from transformers import Qwen3_5ForConditionalGeneration as ModelCls
    except ImportError:
        from transformers import AutoModelForImageTextToText as ModelCls

    src, rev = resolve_model_source(args)
    load_kwargs = {"dtype": torch.bfloat16, "attn_implementation": "sdpa"}
    tok_kwargs = {}
    if rev:
        load_kwargs["revision"] = rev
        tok_kwargs["revision"] = rev
    print(f"[train] loading {src} (revision={rev}) as {ModelCls.__name__}")
    tokenizer = AutoTokenizer.from_pretrained(src, **tok_kwargs)
    # Apply the SAME marker-bearing template the audit validated. Without it,
    # assistant_only_loss silently trains on the full sequence (tool results
    # included) — the exact failure the audit gate exists to block.
    if args.chat_template_file:
        with open(args.chat_template_file) as f:
            tokenizer.chat_template = f.read()
        print(f"[train] chat template from {args.chat_template_file}")
    if "{% generation %}" not in (tokenizer.chat_template or ""):
        print("=" * 72)
        print("[train] *** ABORT: assistant_only_loss=True but the active chat")
        print("[train] template lacks {% generation %} markers. Training would")
        print("[train] run full-sequence loss (teaches fabricating tool outputs).")
        print("[train] Pass --chat-template-file with TRL's marker-bearing")
        print("[train] template (trl/chat_templates/qwen3_5_nothink_training.jinja).")
        print("=" * 72)
        return 4
    model = ModelCls.from_pretrained(src, **load_kwargs)
    model.config.use_cache = False

    # Vision tower stays frozen and out of LoRA (belt: PEFT freezes the base;
    # braces: explicit requires_grad off + exclude_modules below).
    n_frozen = 0
    for name, param in model.named_parameters():
        if "visual" in name or "vision_tower" in name:
            param.requires_grad_(False)
            n_frozen += 1
    print(f"[train] vision params frozen explicitly: {n_frozen}")

    targets = list(LORA_TARGETS)
    if args.gdn_ba:
        targets += LORA_TARGETS_GDN_BA
    lora_cfg = LoraConfig(
        r=32, lora_alpha=64, lora_dropout=0.05,
        target_modules=targets, exclude_modules=VISION_EXCLUDE,
        task_type="CAUSAL_LM")
    model = get_peft_model(model, lora_cfg)

    if getattr(args, "init_adapter", None):
        # r7 protocol: CONTINUED training — initialize the fresh LoRA
        # with the r6 solo adapter's learned weights (same base, same
        # config), then train on the r7 mix.
        from safetensors.torch import load_file
        from peft import set_peft_model_state_dict
        init_sd = load_file(os.path.join(args.init_adapter,
                                         "adapter_model.safetensors"))
        load_result = set_peft_model_state_dict(model, init_sd,
                                                adapter_name="default")
        unexpected = list(getattr(load_result, "unexpected_keys", []) or [])
        print(f"[train] init_adapter {args.init_adapter}: "
              f"{len(init_sd)} tensors loaded "
              f"(unexpected={len(unexpected)})")
        if unexpected:
            print("[train]   e.g.", unexpected[:3])
        if unexpected or not init_sd:
            raise SystemExit("init_adapter: load incomplete — aborting")

    wrapped = [n for n, m in model.named_modules() if isinstance(m, LoraLayer)]
    gdn_wrapped = [n for n in wrapped if "linear_attn" in n]
    vision_wrapped = [n for n in wrapped if "visual" in n or "vision_tower" in n]
    print(f"[train] LoRA-wrapped modules: {len(wrapped)} total, "
          f"{len(gdn_wrapped)} linear_attn, {len(vision_wrapped)} vision")
    for n in gdn_wrapped[:8]:
        print(f"[train]   linear_attn wrapped: {n}")
    if len(gdn_wrapped) > 8:
        print(f"[train]   ... and {len(gdn_wrapped) - 8} more")
    if vision_wrapped:
        print("[train] *** WARNING: vision modules wrapped despite exclusion:",
          vision_wrapped)
    if not gdn_wrapped:
        print("=" * 72)
        print("[train] *** NO linear_attn (Gated DeltaNet) MODULE WAS WRAPPED ***")
        print("[train] The adapter would silently skip 24 of 32 layers' token")
        print("[train] mixing. Check target_modules against the model module")
        print("[train] names. Aborting (override: --allow-missing-gdn).")
        print("=" * 72)
        if not args.allow_missing_gdn:
            return 3
    model.print_trainable_parameters()

    train_ds = load_dataset("json", data_files=args.data)["train"]
    eval_ds = None
    if args.eval_data:
        eval_ds = load_dataset("json", data_files=args.eval_data)["train"]
    print(f"[train] rows: train={len(train_ds)} eval={len(eval_ds) if eval_ds else 0}")

    cfg = SFTConfig(
        output_dir=args.output_dir,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        num_train_epochs=args.epochs,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        # warmup_ratio is not accepted by TRL 1.15's SFTConfig (same family of
        # rejects as group_by_length); absolute steps via --warmup-steps.
        warmup_steps=args.warmup_steps,
        logging_steps=10,
        save_strategy="steps",
        save_steps=args.save_steps,
        save_total_limit=3,
        eval_strategy="steps" if eval_ds is not None else "no",
        eval_steps=args.save_steps,
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        optim="adamw_torch_fused",
        use_liger_kernel=True,          # FLCE: 248K vocab x 32K tokens
        assistant_only_loss=True,       # requires marker-bearing template (audit!)
        packing=False,                  # unverified for GDN recurrent state
        # NOTE: group_by_length deliberately absent — TRL 1.15's SFTConfig does
        # NOT accept it (TypeError; same crash as v6 phase-2). It's a speed knob
        # only; correctness is unaffected. Max's Mac TRL accepts it — Orin does not.
        max_length=65536,  # r6 GO: 64K cap (r6_train max row = 28,873 tok — no truncation delta vs 32K, guard for future rounds)
        report_to=[],
        seed=args.seed,
    )
    trainer = SFTTrainer(model=model, args=cfg, train_dataset=train_ds,
                         eval_dataset=eval_ds, processing_class=tokenizer)

    resume_ckpt = None
    if args.resume:
        from transformers.trainer_utils import get_last_checkpoint
        if os.path.isdir(args.output_dir):
            resume_ckpt = get_last_checkpoint(args.output_dir)
        print(f"[train] resume requested; checkpoint: {resume_ckpt}")
    trainer.train(resume_from_checkpoint=resume_ckpt)

    final_dir = os.path.join(args.output_dir, "final")
    trainer.save_model(final_dir)
    tokenizer.save_pretrained(final_dir)
    print(f"[train] done -> {final_dir}")
    _adapter_key_check(final_dir)
    return 0


def main(argv=None):
    args = parse_args(argv)
    if args.audit_masks > 0:
        return run_audit(args)
    return run_train(args)


if __name__ == "__main__":
    sys.exit(main())
