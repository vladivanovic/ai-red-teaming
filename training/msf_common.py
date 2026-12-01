"""Shared constants for the Qwen3.5-4B Metasploit-MCP data generators.

Extracted from the retired v6 generator chain (gen_data_v6.py /
train_nemotron_mcp.py / train_qwen25_7b_qlora_legacy.py) so the current
generators have a single dependency-free home. The canonical serving
system prompt lives in the redteam profile SOUL.md, not here."""

LAB = "192.168.128.224"

# ---- real MCP tool schemas (compact, as Hermes advertises them) -------------
MCP_TOOLS = [
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_execute",
        "description": "Execute a Metasploit module. 'name' is the module fullname.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "module fullname, e.g. post/windows/gather/hashdump"},
            "type": {"type": "string", "enum": ["exploit", "auxiliary", "post"]},
            "options": {"type": "object", "description": "module datastore options e.g. SESSION, RHOSTS"}},
            "required": ["name", "type"]}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_search_modules",
        "description": "Search Metasploit modules by keyword.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "limit": {"type": "integer"}, "type": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_service_info",
        "description": "List discovered services for a host from the workspace DB.",
        "parameters": {"type": "object", "properties": {
            "host": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer"}, "only_up": {"type": "boolean"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_host_info",
        "description": "List hosts seen in the workspace.",
        "parameters": {"type": "object", "properties": {"addresses": {"type": "string"}, "limit": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_running_stats",
        "description": "List waiting/running/completed module runs by UUID.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_results",
        "description": "Fetch results of a completed module run.",
        "parameters": {"type": "object", "properties": {"uuid": {"type": "string"}}, "required": ["uuid"]}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_session_list",
        "description": "List active Meterpreter/shell sessions.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_info",
        "description": "Show a module's metadata and options.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}, "type": {"type": "string"}}, "required": ["name", "type"]}}},
]
EXEC = "mcp__metasploit__msf_module_execute"

def exec_call(module, options):
    mtype = "post" if module.startswith("post/") else (
        "exploit" if module.startswith("exploit/") else "auxiliary")
    return {"name": EXEC, "arguments": {"name": module, "type": mtype, "options": options}}


FAKE = ["post/windows/gather/credentials/samdump", "exploit/windows/smb/ms17_010_psexec_pwn",
        "post/multi/recon/local_explorer", "auxiliary/scanner/smb/ntlm_grab"]
