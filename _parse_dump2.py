import json, glob, os

dumps = sorted(glob.glob("/home/vlad/.hermes/sessions/request_dump_*.json"), key=os.path.getmtime)
p = dumps[-1]
d = json.load(open(p))
print("reason:", d.get("reason"))
print("error:", str(d.get("error"))[:200])
req = d.get("request")
print("request type:", type(req).__name__)
if isinstance(req, dict):
    for k, v in req.items():
        print(" ", k, type(v).__name__, (len(v) if hasattr(v, "__len__") else ""))
    if "body" in req:
        b = req["body"]
        print("body type:", type(b).__name__, len(b) if hasattr(b, "__len__") else "")
        if isinstance(b, str):
            print(b[:400])
            try:
                bj = json.loads(b)
                print("body keys:", list(bj.keys()))
                msgs = bj.get("messages", [])
                tools = bj.get("tools", [])
                print("messages:", len(msgs), "tools:", len(tools))
                sysc = sum(len(m.get("content") or "") for m in msgs if m.get("role") == "system")
                print("system chars:", sysc, "| tools json chars:", len(json.dumps(tools)))
                for m in msgs:
                    if m.get("role") == "system":
                        print("sys head:", (m.get("content") or "")[:200])
                        print("sys tail:", (m.get("content") or "")[-300:])
                        break
                with open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt", "w") as f:
                    for m in msgs:
                        if m.get("role") == "system":
                            f.write(m.get("content") or "")
                with open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json", "w") as f:
                    json.dump(tools, f)
                print("saved system + tools")
            except Exception as e:
                print("json parse:", e)
elif isinstance(req, str):
    print(req[:500])
