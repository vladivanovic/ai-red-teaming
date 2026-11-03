import json

d = json.load(open('/home/vlad/ai-red-teaming/training_data/consolidated_prompts.json'))
print('keys:', list(d.keys()))
for k, v in d.items():
    if isinstance(v, list):
        print(k, 'list', len(v))
        if v:
            print('first:', str(v[0])[:600])
    elif isinstance(v, dict):
        print(k, 'dict keys:', list(v)[:8])
