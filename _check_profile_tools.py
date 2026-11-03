import os, sys
os.environ["HERMES_HOME"] = "/home/vlad/.hermes/profiles/redteam"
sys.path.insert(0, "/home/vlad/.hermes/hermes-agent")
from hermes_cli.tools_config import _get_platform_tools
from hermes_cli.config import load_config_readonly

cfg = load_config_readonly()
tools = _get_platform_tools(cfg, "discord")
mcp = sorted(t for t in tools if t.startswith("mcp__"))
print("total tools resolved:", len(tools))
print("mcp__metasploit tools:", len(mcp))
for t in mcp:
    print("  ", t)
