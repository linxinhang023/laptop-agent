from mcp.server.mcpserver import MCPServer
from .db import init_db
from .tools import warranty, create_repair

mcp = MCPServer('laptop-after-sales')
mcp.tool()(warranty)
mcp.tool()(create_repair)

if __name__ == '__main__':
    init_db()
    mcp.run(transport='stdio')
