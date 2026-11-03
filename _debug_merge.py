import os, sys, json
os.environ["HERMES_HOME"] = "/home/vlad/.hermes/profiles/redteam"
sys.path.insert(0, "/home/vlad/.hermes/hermes-agent")
from hermes_cli.tools_config import enabled_mcp_server_names, _merge_mcp_servers, _get_platform_tools
from hermes_cli.config import load_config_readonly

cfg = load_config_readonly()
print("mcp_servers:", json.dumps(cfg.get("mcp_servers"), default=str)[:300])
ens = enabled_mcp_server_names(cfg)
print("enabled_mcp_server_names:", ens)
merged = _merge_mcp_servers(cfg, ["terminal", "file", "skills", "metasploit"], set(), True)
print("merge(explicit list, include_default=True):", merged)
merged2 = _merge_mcp_servers(cfg, ["terminal", "file", "skills", "metasploit"], set(), False)
print("merge(explicit list, include_default=False):", merged2)
tools = _get_platform_tools(cfg, "discord")
print("resolved discord tools:", sorted(tools))
