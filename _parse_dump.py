import json, glob, os

dumps = sorted(glob.glob("/home/vlad/.hermes/sessions/request_dump_*.json"), key=os.path.getmtime)
p = dumps[-1]
print("dump:", os.path.basename(p), os.path.getsize(p), "bytes")
d = json.load(open(p))
print("top keys:", list(d.keys())[:12])
# find the request payload
req = d.get("request") or d.get("payload") or d
msgs = req.get("messages") or []
tools = req.get("tools") or []
print("messages:", len(msgs), "| tools:", len(tools))
sys_chars = sum(len(m.get("content") or "") for m in msgs if m.get("role") == "system")
print("system chars:", sys_chars)
tool_chars = len(json.dumps(tools))
print("tools json chars:", tool_chars)
print("model:", req.get("model"))
if tools:
    names = [t.get("function", {}).get("name") for t in tools]
    print("tool names:", names[:40])
    print("total tools:", len(names))
for m in msgs:
    if m.get("role") == "system":
        print("--- system head ---")
        print((m.get("content") or "")[:300])
        print("--- system tail ---")
        print((m.get("content") or "")[-500:])
        break
