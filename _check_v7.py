import json
from transformers import AutoTokenizer

tok = AutoTokenizer.from_pretrained("/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1")
rows = [json.loads(l) for l in open("/home/vlad/ai-red-teaming/training_data/v7_train.jsonl")]
core = [r for r in rows if r["source"].startswith("v7_core")]
print("total rows:", len(rows), "| core rows:", len(core))
has_extra = sum(1 for r in core if "msf_session_stop" in r["text"])
print("core rows containing EXTRA tool 'msf_session_stop':", has_extra, "/", len(core))
lens = sorted(len(tok(r["text"])["input_ids"]) for r in core)
print("core token lens:", lens[:3], "...", lens[-3:])
print("has skills index:", "available_skills" in core[0]["text"])
print("pruned marker check:", core[0]["text"].count("<available_skills>"))
