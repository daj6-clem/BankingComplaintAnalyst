import asyncio
from pathlib import Path
import sys
from uuid import uuid4
import uuid
import json
import os
import time

from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel
from typing import Optional, Any

from src.agent.approval import AgentContext, authorization_middleware, human_approval_middleware
from src.agent.search_agent import SearchOutput
from src.observability.telemetry import measure_agent_usage, measure_latency
from src.observability.telemetry import flush_metrics
from src.observability.logger import log_event


model = ChatOllama(model="qwen3.5:9b", temperature = 0, keep_alive="60m", reasoning = False, num_predict = 1024)

# Shared checkpointer so workflow state survives agent reconstruction within python process
checkpointer = InMemorySaver()

WRITE_TOOLS_BY_ROLE = {
    "analyst": {
        "create_recommendation",
        "create_case_note",
        "request_approval",
        "update_complaint_status"
    },
    "supervisor": {
        "create_recommendation",
        "create_case_note",
        "update_complaint_status",
        "record_approval_decision",
        "close_complaint",        
    }
}


async def build_write_agent(user_context: AgentContext):

    role = user_context["role"]
    if role not in WRITE_TOOLS_BY_ROLE:
        raise PermissionError(f"Unsupported role: {role}")

    mcp_env = os.environ.copy()
    mcp_env["AGENT_USER_ID"] = user_context["user_id"]
    mcp_env["AGENT_ROLE"] = role

    client = MultiServerMCPClient(
        {
            "write": {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "src.mcp.write_mcp"],
                "env": mcp_env,
            }
        }
    )

    tools = await client.get_tools()

    allowed_tools = WRITE_TOOLS_BY_ROLE[role]

    agent_tools = [
        tool for tool in tools
        if tool.name in allowed_tools
    ]

    available_names = {tool.name for tool in agent_tools}
    missing_tools = allowed_tools - available_names

    if missing_tools:
        raise RuntimeError(f"Missing write MCP tools: {sorted(missing_tools)}")
    
    agent = create_agent(
        model = model,
        tools = agent_tools,
        middleware = [authorization_middleware, human_approval_middleware],
        context_schema = AgentContext,
        checkpointer = checkpointer,
        system_prompt = """
                You are the Banking Complaint Resolution write agent.

                You receive complaint information, investigation evidence, policy documents, and a recommendation.

                ANALYST WORKFLOW:
                1. Create a recommendation using create_recommendation.
                2. Create a case note using create_case_note.
                3. Submit an approval request using request_approval.
                4. Update the complaint status to UNDER_REVIEW using
                update_complaint_status, if that transition is permitted.

                Use the supplied reviewer_id as the assigned supervisor
                for the approval request.

                SUPERVISOR WORKFLOW:
                1. Record the explicitly supplied business decision using
                record_approval_decision.
                2. Only if the decision is APPROVED, close the complaint
                using close_complaint when closure information is supplied.

                Do not invent a supervisor decision.
                Do not close a complaint following a REJECTED decision.

                GENERAL RULES:

                - Use only the supplied evidence and policy information.
                - Do not invent evidence, policies, recommendation IDs,
                review request IDs, or reviewer identities.
                - Do not call a tool more than once for the same operation.
                - Respect the authenticated user's available tools.
                - Report the results of each operation.
                - If a tool fails, explain the failure and do not pretend
                that the operation succeeded.
                """
    )

    return agent

async def submit_for_approval(complaint_id: str, evidence: SearchOutput, user_context: AgentContext, reviewer_id: str, thread_id: str,):
    log_event(
        component="write_agent",
        event_type="started",
        message="Starting submit for approval",
        complaint_id=complaint_id
    )
    
    if user_context["role"] != "analyst":
        raise PermissionError("Only analysts can submit cases for approval.")

    agent = await build_write_agent(user_context)

    evidence_payload = evidence.model_dump(mode = "json")

    prompt = f"""
        Prepare and submit the following complaint investigation
        for supervisor approval.

        COMPLAINT ID:
        {complaint_id}

        ASSIGNED SUPERVISOR ID:
        {reviewer_id}

        INVESTIGATION RESULTS:
        {json.dumps(evidence_payload, indent=2)}

        Create a recommendation and a case note.

        Submit an approval request using the recommendation ID returned by create_recommendation.

        Update the complaint status to UNDER_REVIEW if permitted.

        Do not repeat successful operations.

        Return the results of all operations.
        """

    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }

    start_time = time.perf_counter()
    run_id = str(uuid.uuid4())
    try:
        response = await agent.ainvoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": prompt
                    }
                ]
            },
            config = config,
            context = user_context
        )
    finally:
        duration = measure_latency(
            agent_name = "write_agent",
            operation = "submit_for_approval",
            start_time = start_time,
            run_id = run_id
        )

        log_event(
            component="write_agent",
            event_type="agent_completed",
            message="Submit for approval completed",
            complaint_id=complaint_id,
            latency_seconds=duration
        )

    usage = measure_agent_usage(
        response,
        agent_name = "write_agent",
        operation = "submit_for_approval",
        run_id = run_id
    )

    print("\n--- WRITE AGENT PERFORMANCE: SUBMIT FOR APPROVAL ---")
    print(f"Input tokens: {usage['input_tokens']}")
    print(f"Output tokens: {usage['output_tokens']}")
    print(f"Total tokens: {usage['total_tokens']}")
    print(f"LLM calls: {usage['llm_calls']}")
    print(f"Execution time: {duration:.2f}s")

    return agent, response, config

async def review_case(complaint_id: str, review_request_id: str, evidence: SearchOutput, user_context: AgentContext, decision: str, reason: str, thread_id: str, close_information: dict | None = None,):
    log_event(
        component="write_agent",
        event_type="started",
        message="Starting case review",
        complaint_id=complaint_id
    )

    if user_context["role"] != "supervisor":
        raise PermissionError("Only supervisors can review approval requests.")

    if decision not in ["APPROVED", "REJECTED"]:
        raise ValueError("Decision must be APPROVED or REJECTED.")

    agent = await build_write_agent(user_context)

    evidence_payload = evidence.model_dump(mode="json")

    prompt = f"""
        Review the following complaint approval request.

        COMPLAINT ID:
        {complaint_id}

        REVIEW REQUEST ID:
        {review_request_id}

        INVESTIGATION RESULTS:
        {json.dumps(evidence_payload, indent=2)}

        SUPERVISOR'S BUSINESS DECISION:
        {decision}

        DECISION REASON:
        {reason}

        Record the supplied decision using record_approval_decision.

        Do not change the supplied decision.

        {
            "If the decision is APPROVED, close the complaint using close_complaint "
            "and the following closure information: " + json.dumps(close_information)
            if decision == "APPROVED" and close_information
            else "Do not close the complaint in this workflow."
        }

        Return the results of the operations.
        """

    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }

    run_id = str(uuid.uuid4())
    start_time = time.perf_counter()
    try:
        response = await agent.ainvoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": prompt
                    }
                ]
            },
            config = config,
            context = user_context,
        )
    finally:
        duration = measure_latency(
            agent_name = "write_agent",
            operation = "review_case",
            start_time = start_time,
            run_id = run_id
        )

        log_event(
            component="write_agent",
            event_type="agent_completed",
            message="Review case completed.",
            complaint_id=complaint_id,
            latency_seconds=duration
        )

    usage = measure_agent_usage(
        response,
        agent_name="write_agent",
        operation="review_case",
        run_id = run_id
    )

    print("\n--- WRITE AGENT PERFORMANCE: REVIEW CASE ---")
    print(f"Input tokens: {usage['input_tokens']}")
    print(f"Output tokens: {usage['output_tokens']}")
    print(f"Total tokens: {usage['total_tokens']}")
    print(f"LLM calls: {usage['llm_calls']}")
    print(f"Execution time: {duration:.2f}s")

    return agent, response, config


# Resume HITL interrupt
async def resume_write_agent(agent, config: dict, user_context: AgentContext, decisions: list[dict],):
    response = await agent.ainvoke(
        Command(
            resume = {
                "decisions": decisions
            }
        ),
        config = config,
        context = user_context,
    )

    return response

if __name__ == "__main__":

    async def main():

        from src.agent.search_agent import run_search

        analyst_context = {
            "user_id": "EMP001",
            "role": "analyst"
        }

        evidence = await run_search(
            complaint_id="CMP001",
            user_context=analyst_context
        )

        agent, response, config = await submit_for_approval(
            complaint_id="CMP001",
            evidence=evidence,
            user_context=analyst_context,
            reviewer_id="EMP007",
            thread_id=f"write:CMP001:{uuid4()}"
        )

        print("\nWrite Agent Response:")
        print(response)

        if response.get("__interrupt__"):
            print("\nHuman approval is required before execution continues.")

        if response.get("__interrupt__"):
            print("\n Human approval required before execution continues.")

        flush_metrics()

    asyncio.run(main())
