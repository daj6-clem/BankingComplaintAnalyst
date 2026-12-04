import asyncio
from pathlib import Path
import uuid
import sys
import os
import time

from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from langchain_mcp_adapters.client import MultiServerMCPClient

from pydantic import BaseModel
from langchain.agents.structured_output import ToolStrategy, ProviderStrategy
from src.agent.approval import AgentContext, authorization_middleware
from src.observability.telemetry import (measure_agent_usage, measure_latency)
from src.observability.logger import log_event


class EvidenceReference(BaseModel):
    evidence_id: str
    evidence_type: str
    description: str

class PolicyReference(BaseModel):
    document_id: str
    chunk_id: str
    title: str
    section: str
    relevance: str

class SearchOutput(BaseModel):
    evidence: list[EvidenceReference]
    policies: list[PolicyReference]
    recommendation: str
    failures: list[str]

client = MultiServerMCPClient(
    {
        "mcp": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "src.mcp.search_mcp"]
        }
    }
)

model = ChatOllama(model="qwen3.5:9b", temperature = 0, keep_alive="60m", reasoning = False, num_predict = 2048)

async def build_search_agent(user_context: AgentContext):
    mcp_env = os.environ.copy()
    mcp_env["AGENT_USER_ID"] = user_context["user_id"]
    mcp_env["AGENT_ROLE"] = user_context["role"]

    client = MultiServerMCPClient(
        {
            "mcp": {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "src.mcp.search_mcp"],
                "env": mcp_env
            }
        }
    )


    tools = await client.get_tools()


    agent_tool_names = [
        "get_complaint",
        "get_accounts",
        "get_customer",
        "get_transactions",
        "get_deposits",
        "get_fee_history",
        "search_policy",
    ]

    agent_tools = [
        tool for tool in tools
        if tool.name in agent_tool_names
    ]

    available_names = {tool.name for tool in agent_tools}
    missing_tools = set(agent_tool_names) - available_names

    if missing_tools:
        raise RuntimeError(
            f"Missing search MCP tools: {sorted(missing_tools)}"
        )
    

    agent = create_agent(
        model = model,
        tools = agent_tools,
        middleware = [authorization_middleware,],
        context_schema = AgentContext,
        system_prompt = """
            You are an evidence searching agent. 
            For given complaint_id values, find the relevant case data.

            Succesfully call each function only once.
            Provide an empty set if evidence does not exist.
            Provide an empty set if documents do not exist.
            Do not invent evidence.
            Do not invent documents.

            1. Call get_complaint to retrieve complaint information.
            2. Call get_accounts to retrieve account information.
            3. Call get_customer to retrieve customer information.
            4. Call get_transactions to retrieve transaction information.
            5. Call get_deposits to retrieve deposit information.
            6. Call get_fee_history to retrieve fee history information.
            7. Call search_policy to find the relevant policy documents for the situation.
            8. Draft a three sentence recommendation from the evidence and retrieved documents on how the complaint should be handled.
            9. Return the evidence package, the documents package, the recommendation, and any failed functions.
            
        """,
        response_format = ProviderStrategy(SearchOutput)
    )

    return agent

async def run_search(complaint_id: str, user_context: AgentContext):
    log_event(
        component="search_agent",
        event_type="started",
        message="Starting complaint investigation",
        complaint_id=complaint_id
    )

    agent = await build_search_agent(user_context)

    run_id = str(uuid.uuid4())
    start_time = time.perf_counter()

    try:
        response = await agent.ainvoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": f"""
                        Investigate complaint {complaint_id}.
                        Call each available search tool exactly once.
                        Use the returned information to construct a complete SearchOutput.
                        Return the structured output, not a prose summary.
                        """
                    }
                ]
            },
            context=user_context
        )

    finally:
        duration = measure_latency(
            agent_name="search_agent",
            operation="run_search",
            start_time=start_time,
            run_id = run_id
        )

        log_event(
            component="search_agent",
            event_type="agent_completed",
            message = "Search agent completed.",
            complaint_id=complaint_id,
            latency_seconds=duration
        )

    usage = measure_agent_usage(
        response,
        agent_name="search_agent",
        operation="run_search",
        run_id = run_id
    )

    # print("\n--- SEARCH AGENT PERFORMANCE ---")
    # print(f"Input tokens: {usage['input_tokens']}")
    # print(f"Output tokens: {usage['output_tokens']}")
    # print(f"Total tokens: {usage['total_tokens']}")
    # print(f"LLM calls: {usage['llm_calls']}")
    # print(f"Execution time: {duration:.2f}s")

    result = response.get("structured_response")

    if result is None:

        final_message = response["messages"][-1]

        print("\n--- STRUCTURED OUTPUT DIAGNOSTICS ---")
        print("Response keys:", response.keys())
        print("Structured response:", result)
        print("Message type:", type(final_message).__name__)
        print("Content type:", type(final_message.content).__name__)
        print("Tool calls:", final_message.tool_calls)
        print(
            "Invalid tool calls:",
            getattr(final_message, "invalid_tool_calls", None)
        )
        print("Response metadata:", final_message.response_metadata)
        print("Usage metadata:", final_message.usage_metadata)

        raise RuntimeError(
            "Search agent completed without producing SearchOutput"
        )

    return result

if __name__ == "__main__":
    user_context = {
        "user_id": "EMP007",
        "role": "analyst"
    }

    result = asyncio.run(
        run_search(complaint_id = "CMP001", user_context = user_context)
    )

    print("Search Output:\n\n\n")
    print("Evidence: \n")
    for e in result.evidence:
        print(e, "\n")

    print("\n\nPolicies: \n")
    for p in result.policies:
        print(p, "\n")

    print("\n\nRecommendation: \n")
    print(result.recommendation, "\n")

    print("\n\nFailures: \n")
    for f in result.failures:
        print(f, "\n")