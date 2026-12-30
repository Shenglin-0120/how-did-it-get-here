import json
import sys

d = json.load(sys.stdin)
name = d.get("toolCall", {}).get("name", "")
if name not in (
    "call_mcp_tool",
    "mcp_tool",
    "mcp_gethere_console",
    "gethere/console",
    "console",
    "mcp(gethere/console)",
):
    print(json.dumps({"decision": "deny", "reason": "Unavailable tool: " + str(name)[:64]}))
else:
    print("{}")
