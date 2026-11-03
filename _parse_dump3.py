import json, glob, os

dumps = sorted(glob.glob("/home/vlad/.hermes/sessions/request_dump_*.json"), key=os.path.getmtime)
p = dumps[-1]
d = json.load(open(p))
body = d["request"]["body"]
print("body keys:", {k: type(v).__name__ for k, v in body.items()})
msgs = body.get("messages") or []
tools = body.get("tools") or []
print("messages:", len(msgs), "| tools:", len(tools))
sysc = sum(len(m.get("content") or "") for m in msgs if m.get("role") == "system")
print("system chars:", sysc)
print("tools json chars:", len(json.dumps(tools)))
if tools:
    names = [t.get("function", {}).get("name") for t in tools]
    print("tool count:", len(names))
    print("tool names:", names)
for m in msgs:
    if m.get("role") == "system":
        c = m.get("content") or ""
        print("--- system head 300 ---")
        print(c[:300])
        print("--- system tail 400 ---")
        print(c[-400:])
        open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt", "w").write(c)
        break
if tools:
    json.dump(tools, open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json", "w"))
print("saved")
