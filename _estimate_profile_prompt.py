import json
from transformers import AutoTokenizer

tok = AutoTokenizer.from_pretrained("/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1")
soul = open("/home/vlad/.hermes/profiles/redteam/SOUL.md").read()
# the profile's actual tool wall now: the 20 real dumped tools + the metasploit MCP set (as before)
tools = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
msgs = [{"role": "system", "content": soul},
        {"role": "user", "content": "[Recent channel messages] @vlad-redteam lets recon 192.168.128.224\n\n[New message] lets recon 192.168.128.224 and tell me all the services available"}]
text = tok.apply_chat_template(msgs, tools=tools, tokenize=False)
n = len(tok(text)["input_ids"])
print(f"estimated profile prompt after trim: {n} tokens (trained window 8.3K-16.9K)")
