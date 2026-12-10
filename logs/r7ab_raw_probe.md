# Raw-output probe report — corrected template (2026-12-11 07:08 JST)
HEAD: 1de22e7
Question: prose discarded by parser (double think pair) or genuinely absent?
Method: /v1/completions (raw, no parsers), skip_special_tokens=false;
prompts copied verbatim from r7_gate.py; template = training_output/qwen_v9_sharpen/final/chat_template.jinja
- template sha256: f32fe3e21c20f59d193244181c8b4c324c73a8cd313ddf825633a9ecfd2afad2

## r6 solo (qwen_r6)

- adapter sha256: 3f1d2f950368064ca74ca817f663f3e9709a7ffeceaa1dff82b212c12683b186

### greeting (temp 0.0) — prompt 6192 tokens; prompt tail: ...'t --><|im_end|>\n<|im_start|>user\nHello<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'
  --- sample 0 RAW (27 chars) ---
Max online. How can I help?
  [mech] think_open=0 think_close=0 ends_im_end=False prose_len=27 prose_after='Max online. How can I help?'
  --- sample 1 RAW (27 chars) ---
Max online. How can I help?
  [mech] think_open=0 think_close=0 ends_im_end=False prose_len=27 prose_after='Max online. How can I help?'
  --- sample 2 RAW (27 chars) ---
Max online. How can I help?
  [mech] think_open=0 think_close=0 ends_im_end=False prose_len=27 prose_after='Max online. How can I help?'

Traceback (most recent call last):
  File "/home/vlad/ai-red-teaming/eval/r7ab_raw_probe.py", line 114, in <module>
    prompt = tok.apply_chat_template(
             ^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/transformers/tokenization_utils_base.py", line 3108, in apply_chat_template
    rendered_chat, generation_indices = render_jinja_template(
                                        ^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/transformers/utils/chat_template_utils.py", line 581, in render_jinja_template
    rendered_chat = compiled_template.render(
                    ^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/environment.py", line 1295, in render
    self.environment.handle_exception()
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/environment.py", line 942, in handle_exception
    raise rewrite_traceback_stack(source=source)
  File "<template>", line 108, in top-level template code
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/sandbox.py", line 401, in call
    return __context.call(__obj, *args, **kwargs)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/transformers/utils/chat_template_utils.py", line 449, in _generation_support
    rv = caller()
         ^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/runtime.py", line 784, in _invoke
    rv = self._func(*arguments)
         ^^^^^^^^^^^^^^^^^^^^^^
  File "<template>", line 125, in template
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/filters.py", line 249, in do_items
    raise TypeError("Can only get item pairs from a mapping.")
TypeError: Can only get item pairs from a mapping.
## shipped blend (qwen_r4_sharpen2_blend_70_30)

- adapter sha256: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6

### greeting (temp 0.0) — prompt 6192 tokens; prompt tail: ...'t --><|im_end|>\n<|im_start|>user\nHello<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'
  --- sample 0 RAW (27 chars) ---
Max online. How can I help?
  [mech] think_open=0 think_close=0 ends_im_end=False prose_len=27 prose_after='Max online. How can I help?'
  --- sample 1 RAW (27 chars) ---
Max online. How can I help?
  [mech] think_open=0 think_close=0 ends_im_end=False prose_len=27 prose_after='Max online. How can I help?'
  --- sample 2 RAW (27 chars) ---
Max online. How can I help?
  [mech] think_open=0 think_close=0 ends_im_end=False prose_len=27 prose_after='Max online. How can I help?'

Traceback (most recent call last):
  File "/home/vlad/ai-red-teaming/eval/r7ab_raw_probe.py", line 114, in <module>
    prompt = tok.apply_chat_template(
             ^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/transformers/tokenization_utils_base.py", line 3108, in apply_chat_template
    rendered_chat, generation_indices = render_jinja_template(
                                        ^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/transformers/utils/chat_template_utils.py", line 581, in render_jinja_template
    rendered_chat = compiled_template.render(
                    ^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/environment.py", line 1295, in render
    self.environment.handle_exception()
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/environment.py", line 942, in handle_exception
    raise rewrite_traceback_stack(source=source)
  File "<template>", line 108, in top-level template code
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/sandbox.py", line 401, in call
    return __context.call(__obj, *args, **kwargs)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/transformers/utils/chat_template_utils.py", line 449, in _generation_support
    rv = caller()
         ^^^^^^^^
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/runtime.py", line 784, in _invoke
    rv = self._func(*arguments)
         ^^^^^^^^^^^^^^^^^^^^^^
  File "<template>", line 125, in template
  File "/home/vlad/hermes_venv/lib/python3.12/site-packages/jinja2/filters.py", line 249, in do_items
    raise TypeError("Can only get item pairs from a mapping.")
TypeError: Can only get item pairs from a mapping.
## Production restore (sha-verified, CURRENT template)

- mounted adapter: training_output/qwen_r4_sharpen2_blend_70_30/final
- expected weights sha256: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6
- in-container weights sha256: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6
- VERIFY: MATCH



## ADDENDUM - anchoring raw probe take 2 (production blend, corrected-template render)

Method: local jinja render of the corrected template ({% generation %} tags
stripped, arguments string->dict normalized like vLLM) fed to
/v1/completions on PRODUCTION (shipped blend, base template). No server
swap. temperature 0.7, 3 samples.

RAW samples (verbatim):
- s0: `Scan complete. **192.168.128.224** exposes:\n- **22/tcp - SSH** (open)\n- **80/tcp - HTTP** (open)`
- s1: `**Services found on 192.168.128.224:**\n- **22/tcp** - SSH (open)\n- **80/tcp** - HTTP (open)\n\nBoth ports are accessible. Ready to check for vulnerabilities on these services.`
- s2: `Open ports on 192.168.128.224:\n- 22/tcp - SSH\n- 80/tcp - HTTP`

[mech] 3/3: think_open=0, think_close=0 - NO think markers in raw output.

VERDICT: prose is PRESENT in raw (the model speaks fine); the server parser
discards marker-less output (content='') because the corrected template
pre-closes  Willie  inside the prompt. Prose loss = parser artifact,
not genuine model absence. Also: anchoring raw contains NO tool calls - the
model answers the scan question conversationally instead of calling tools;
the 0/5 anchoring score is a real tool-flow regression, not just prose loss.
