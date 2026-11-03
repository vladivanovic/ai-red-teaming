
import json, re, random
from collections import Counter
from transformers import AutoTokenizer
tok = AutoTokenizer.from_pretrained("/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1")
p1=[json.loads(l) for l in open("/home/vlad/ai-red-teaming/training_data/v6_phase1.jsonl")]
p2=[json.loads(l) for l in open("/home/vlad/ai-red-teaming/training_data/v6_phase2.jsonl")]
print("phase1:", len(p1), "| phase2:", len(p2))
print("p1 mix:", Counter(r["source"] for r in p1).most_common())
# discipline checks
st = [r for r in p1 if r["source"].startswith("v6_smalltalk")]
bad_st = [r for r in st if "<TOOLCALL>" in r["text"]]
print(f"smalltalk rows: {len(st)} | rows containing TOOLCALL (should be 0): {len(bad_st)}")
mcp = [r for r in p1 if r["source"].startswith("v6_mcp")]
no_call = [r for r in mcp if "<TOOLCALL>" not in r["text"] and "NOT a valid" not in r["text"]]
print(f"mcp rows: {len(mcp)} | missing tool call: {len(no_call)}")
neg = [r for r in p1 if r["source"]=="v6_mcp_negative"]
rej = [r for r in neg if "NOT a valid Metasploit module" in r["text"]]
print(f"negatives: {len(neg)} | with rejection template: {len(rej)}")
# module names valid?
tree=json.load(open("/home/vlad/ai-red-teaming/training_data/msf_module_tree.json"))
ALL=set(tree["auxiliary"])|set(tree["post"])|{m["name"] if isinstance(m,dict) else m for m in json.load(open("/home/vlad/ai-red-teaming/training_data/msf_exploits.json"))}
bad=set()
for r in p1+p2:
    for m in re.findall(r'"name":\s*"((?:post|exploit|auxiliary)/[^"]+)"', r["text"]):
        if m not in ALL: bad.add(m)
print("invalid module names:", bad or "NONE")
# grain of truth: tool names
names=Counter(re.findall(r'<TOOLCALL>\[\{"name":\s*"([^"]+)"', " ".join(r["text"] for r in p1+p2)))
print("tool names used:", names.most_common(8))
# token stats
rng=random.Random(0)
s1=rng.sample(p1,40); s2=p2
l1=[len(tok(r["text"])["input_ids"]) for r in s1]
l2=sorted(len(tok(r["text"])["input_ids"]) for r in s2)
print(f"p1 sample lens: min={min(l1)} med={sorted(l1)[20]} max={max(l1)}")
print("p2 lens:", l2)
print("p1 approx tokens:", sum(len(tok(r["text"])["input_ids"]) for r in s1)//40*len(p1))
