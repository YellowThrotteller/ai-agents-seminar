# An MCP server: give ANY AI app (Claude, Copilot, your own agent) a new tool
# (MCP Python SDK 2.x; in 1.x the class was called FastMCP)
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("placements")

@mcp.tool()
def count_openings(role: str) -> int:
    """How many open jobs we know for a role."""
    openings = {"data scientist": 12, "ai engineer": 8}
    return openings.get(role.lower(), 0)

if __name__ == "__main__":
    mcp.run(transport="stdio")
