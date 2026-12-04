import asyncio
from fastmcp import Client

async def main():
    async with Client("https://jimmy-juncture-relax.ngrok-free.dev/mcp") as client:
        tools = await client.list_tools()

        print("\nAvailable MCP tools:")

        for tool in tools:
            print(f"- {tool.name}: {tool.description}")

if __name__ == "__main__":
    asyncio.run(main())