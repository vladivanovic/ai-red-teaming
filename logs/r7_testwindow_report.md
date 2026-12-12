# r7 TEST WINDOW report (2026-12-12 17:45 JST)
HEAD: 5616a55
Mode: TEST WINDOW (not the swap); decision on Vlad after fresh-thread test.

## Deployment
- container: mjolnir-v9 (unless-stopped, nvidia, util 0.6, :8001)
- adapter: training_output/qwen_r7/final (sha expected fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc)
- stack: adapter template (--chat-template), NO reasoning parser, qwen3_xml

## Verification
- in-container adapter sha256: fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc
- container Binds: ["/home/vlad/ai-red-teaming/training_output/qwen_r7/final/chat_template.jinja:/models/chat_template.jinja:ro","/home/vlad/models/Qwen3.5-4B:/models/base:ro","/home/vlad/ai-red-teaming/training_output/qwen_r7/final:/models/adapter:ro"]
- /v1/models: ["qwen35-base", "redteam-qwen"]
- PASS: Binds show qwen_r7/final
- PASS: /v1/models serves redteam-qwen
- smoke greeting content: Ready when you are.
- PASS: greeting returns prose (non-empty)
- smoke tool-call: TOOLCALL mcp__metasploit__msf_module_execute args={"name": "portscan", "type": "auxiliary", "options": {"RHOSTS": "192.168.128.224"}}
- PASS: one tool call parses (qwen3_xml)

## RESULT: MATCH — r7 test window LIVE for fresh-thread test
