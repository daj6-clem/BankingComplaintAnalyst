### LANGGRAPH STATEGRAPH WITH SEARCH AND WRITE NODES ####
### TODO:
#       - Fix interrupts (they're triggering twice, reason likely in supervisor_review()
#       - Run flow start to finish with the test run in main
#       - Fix write issue when changing state
#       - Fix hardcoding in 

from pydantic import BaseModel
from typing import TypedDict, Optional, Any
from uuid import uuid4
import json
import asyncio

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.memory import InMemorySaver
from langchain_core.messages import ToolMessage

from src.agent.search_agent import run_search, SearchOutput
from src.agent.write_agent import submit_for_approval, review_case, build_write_agent, resume_write_agent
from src.observability.telemetry import flush_metrics

class ComplaintWorkflowState(TypedDict):
    orchestrator_steps: int
    analyst_turns: int
    supervisor_turns: int
    tool_approval_count: int

    complaint_id: str

    analyst_context: dict
    supervisor_context: Optional[dict]

    reviewer_id: str
    review_request_id: Optional[str]

    evidence: Optional[dict]

    decision: Optional[str]
    decision_reason: Optional[str]
    close_information: Optional[dict]

    write_interrupt: Optional[Any]
    tool_decisions: Optional[list]

    write_result: Optional[dict]

    analyst_write_thread_id: str
    supervisor_write_thread_id: str

    status: str
    error: Optional[str]

MAX_WORKFLOW_STEPS = 25
MAX_SUPERVISOR_TURNS = 3
MAX_ANALYST_TURNS = 3
MAX_TOOL_APPROVALS = 5

def fail(reason: str):
    return {
        "status": "failed",
        "error": reason
    }

def increment_step(state):
    steps = state.get("orchestrator_steps", 0)

    if steps >= MAX_WORKFLOW_STEPS:
        return fail(f"Workflow exceeded {MAX_WORKFLOW_STEPS} steps")

    return {
        "orchestrator_steps": steps + 1
    }

def consume_analyst_turn(state):
    turns = state.get("analyst_turns", 0)

    if turns >= MAX_ANALYST_TURNS:
        return fail(f"Analyst exceeded {MAX_ANALYST_TURNS} turns")

    return {"analyst_turns": turns + 1}

def consume_supervisor_turn(state):
    turns = state.get("supervisor_turns", 0)

    if turns >= MAX_SUPERVISOR_TURNS:
        return fail(f"Supervisor exceeded {MAX_SUPERVISOR_TURNS} turns")

    return {"supervisor_turns": turns + 1}

def consume_tool_approval(state):
    approvals = state.get("tool_approval_count", 0)

    if approvals >= MAX_TOOL_APPROVALS:
        return fail(f"Tool approval limit {MAX_TOOL_APPROVALS} exceeded")

    return {"tool_approval_count": approvals + 1}




def find_value(data, key):
    if isinstance(data, dict):
        if key in data:
            return data[key]

        for value in data.values():
            result = find_value(value, key)
            if result is not None:
                return result

    elif isinstance(data, list):
        for value in data:
            result = find_value(value, key)
            if result is not None:
                return result

    return None

def extract_review_request_id(response):
    messages = response.get("messages", [])

    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            continue

        if message.name != "request_approval":
            continue

        result = (
            message.artifact.get("structured_content")
            if message.artifact
            else None
        )

        if result is None:
            content = message.content

            if isinstance(content, list):
                for block in content:
                    if block.get("type") == "text":
                        result = json.loads(block["text"])
                        break
            elif isinstance(content, str):
                result = json.loads(content)

        if not isinstance(result, dict):
            raise RuntimeError("request_approval returned an invalid response.")

        if not result.get("success"):
            raise RuntimeError(f"request_approval failed: {result.get('error')}")

        data = result.get("data") or {}
        review_request_id = data.get("review_request_id")

        if not review_request_id:
            raise RuntimeError("request_approval succeeded but returned no review_request_id.")

        return review_request_id

    raise RuntimeError("No request_approval ToolMessage was found.")

async def investigate(state:ComplaintWorkflowState):
    try:
        evidence = await run_search(complaint_id = state["complaint_id"], user_context = state["analyst_context"],)

        return {
            "evidence": evidence.model_dump(mode="json"),
            "status": "investigation_complete",
            "error": None,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc)
        }

async def analyst_submission(state: ComplaintWorkflowState):
    try:
        evidence = SearchOutput.model_validate(state["evidence"])

        agent, response, config = await submit_for_approval(
            complaint_id = state["complaint_id"],
            evidence = evidence,
            user_context = state["analyst_context"],
            reviewer_id = state["reviewer_id"],
            thread_id = state["analyst_write_thread_id"],
        )

        from langchain_core.messages import ToolMessage
        print("\n--- ANALYST WRITE AGENT DEBUG ---")
        for message in response.get("messages", []):
            if isinstance(message, ToolMessage):
                print(f"\nTOOL: {message.name}")
                print(f"CONTENT: {message.content}")

        print("\nFINAL WRITE AGENT RESPONSE:")
        print(response)

        if response.get("__interrupt__"):
            raise RuntimeError("Unexpected HITL interrupt during analyst submission.")

        review_request_id = extract_review_request_id(response)

        return {
            "review_request_id": review_request_id,
            "status": "awaiting_supervisor",
            "error": None,
        }
    
    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
        }

def supervisor_review(state: ComplaintWorkflowState):
    review = interrupt({
        "type": "supervisor_review",
        "review_request_id": state["review_request_id"],
        "complaint_id": state["complaint_id"],
        "message": "Supervisor decision required.",
    })

    supervisor_context = review["supervisor_context"]

    if supervisor_context["role"] != "supervisor":
        raise PermissionError(
            "Only supervisors can review approval requests."
        )

    decision = review["decision"]

    if decision not in ["APPROVED", "REJECTED"]:
        raise ValueError("Invalid supervisor decision.")

    return {
        "supervisor_context": review["supervisor_context"],
        "decision": review["decision"],
        "decision_reason": review["decision_reason"],
        "close_information": review.get("close_information"),
        "status": "supervisor_decision_received",
    }

async def execute_supervisor_review(state: ComplaintWorkflowState):
    try:
        evidence = SearchOutput.model_validate(state["evidence"])

        agent, response, config = await review_case(
            complaint_id = state["complaint_id"],
            review_request_id = state["review_request_id"],
            evidence = evidence,
            user_context = state["supervisor_context"],
            decision = state["decision"],
            reason = state["decision_reason"],
            thread_id = state["supervisor_write_thread_id"],
            close_information = state["close_information"],
        )

        interrupts = response.get("__interrupt__", [])

        if interrupts:
            interrupt_payload = [
                {
                    "value": getattr(item, "value", str(item))
                }
                for item in interrupts
            ]

            return {
                "write_interrupt": interrupt_payload,
                "status": "awaiting_tool_approval",
                "error": None,
            }

        return {
            "write_result": response,
            "write_interrupt": None,
            "status": "completed",
            "error": None,
        }

    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
        }

def approve_write_execution(state: ComplaintWorkflowState):
    approval = interrupt({
        "type": "tool_approval",
        "complaint_id": state["complaint_id"],
        "pending_operations": state["write_interrupt"],
        "message": "The supervisor write agent requires tool execution approval."
    })

    decision = approval["decision"]

    if decision not in ["approve", "reject"]:
        raise ValueError("Invalid tool execution decision.")

    return {
        "tool_decisions": [
            {
                "type": decision
            }
        ],
        "status": "resuming_write_agent",
    }

async def resume_supervisor_write(state: ComplaintWorkflowState):
    try:
        agent = await build_write_agent(
            state["supervisor_context"]
        )

        config = {
            "configurable": {
                "thread_id": state["supervisor_write_thread_id"]
            }
        }

        response = await resume_write_agent(
            agent = agent,
            config = config,
            user_context = state["supervisor_context"],
            decisions = state["tool_decisions"],
        )

        interrupts = response.get("__interrupt__", [])

        if interrupts:
            return {
                "write_interrupt": [
                    {
                        "value": getattr(item, "value", str(item))
                    }
                    for item in interrupts
                ],
                "tool_decisions": None,
                "status": "awaiting_tool_approval",
                "error": None,
            }

        return {
            "write_result": response,
            "write_interrupt": None,
            "tool_decisions": None,
            "status": "completed",
            "error": None,
        }

    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
        }

def workflow_step_guard(state):
    return increment_step(state)

def route_after_investigation(state):
    if state["status"] == "failed":
        return END

    return "analyst_submission"

def route_after_submission(state):
    if state["status"] == "failed":
        return END

    return "supervisor_review"

def route_after_supervisor_execution(state):
    if state["status"] == "failed":
        return END

    if state["status"] == "awaiting_tool_approval":
        return "approve_write_execution"

    return END

def route_after_child_resume(state):
    if state["status"] == "failed":
        return END

    if state["status"] == "awaiting_tool_approval":
        return "approve_write_execution"

    return END

def route_guard(state):
    if state["status"] == "failed":
        return END
    return "continue"

def build_workflow(checkpointer):
    graph = StateGraph(ComplaintWorkflowState)

    graph.add_node("workflow_step_guard", workflow_step_guard),
    graph.add_node("analyst_turn_guard", consume_analyst_turn)
    graph.add_node("supervisor_turn_guard", consume_supervisor_turn)
    graph.add_node("tool_approval_guard", consume_tool_approval)

    graph.add_node("investigate", investigate)
    graph.add_node("analyst_submission", analyst_submission)
    graph.add_node("supervisor_review", supervisor_review)
    graph.add_node("execute_supervisor_review", execute_supervisor_review)
    graph.add_node("approve_write_execution", approve_write_execution)
    graph.add_node("resume_supervisor_write", resume_supervisor_write)

    graph.add_edge(START, "workflow_step_guard")

    graph.add_conditional_edges("workflow_step_guard", route_guard, {
        END: END,
        "continue": "investigate",
    },)

    graph.add_conditional_edges("investigate", route_after_investigation,{
        END: END,
        "analyst_submission": "analyst_turn_guard"
    },)

    graph.add_conditional_edges("analyst_turn_guard", route_guard,{
        END: END,
        "continue": "analyst_submission",
    },)

    graph.add_conditional_edges("analyst_submission", route_after_submission, {
        END: END,
        "supervisor_review": "supervisor_review",
    },)

    graph.add_edge("supervisor_review", "supervisor_turn_guard")

    graph.add_conditional_edges("supervisor_turn_guard", route_guard, {
        END: END,
        "continue": "execute_supervisor_review",
    },)

    graph.add_conditional_edges("execute_supervisor_review", route_after_supervisor_execution, {
        END: END,
        "approve_write_execution": "tool_approval_guard",
    },)

    graph.add_conditional_edges("tool_approval_guard", route_guard, {
        END: END,
        "continue": "approve_write_execution",
    },)

    graph.add_edge("approve_write_execution", "resume_supervisor_write")
    graph.add_conditional_edges("resume_supervisor_write", route_after_child_resume, {
        END: END,
        "approve_write_execution":"tool_approval_guard",
    },)

    return graph.compile(checkpointer = checkpointer)

async def main():

    workflow_checkpointer = InMemorySaver()

    workflow = build_workflow(workflow_checkpointer)

    parent_thread_id = f"complaint:{uuid4()}"

    analyst_context = {
        "user_id": "EMP001",
        "role": "analyst",
    }

    initial_state = {
        "orchestrator_steps": 0,

        "analyst_turns": 0,
        "supervisor_turns": 0,

        "tool_approval_count": 0,

        "complaint_id": "CMP004",

        "analyst_write_thread_id": f"analyst:{uuid4()}",
        "supervisor_write_thread_id": f"supervisor:{uuid4()}",

        "analyst_context": analyst_context,
        "supervisor_context": None,

        "reviewer_id": "EMP007",
        "review_request_id": None,

        "evidence": None,

        "decision": None,
        "decision_reason": None,
        "close_information": None,

        "write_interrupt": None,
        "tool_decisions": None,

        "write_result": None,

        "status": "started",
        "error": None,
    }

    config = {
        "configurable": {
            "thread_id": parent_thread_id
        }
    }

    result = await workflow.ainvoke(
        initial_state,
        config=config
    )

    print("\nWORKFLOW RESULT:")
    print(result)

    if result.get("__interrupt__"):
        print("\nWORKFLOW INTERRUPTED:")
        print(result["__interrupt__"])

        result = await workflow.ainvoke(
            Command(
                resume={
                    "supervisor_context": {
                        "user_id": "EMP007",
                        "role": "supervisor"
                    },
                    "decision": "APPROVED",
                    "decision_reason": "Investigation reviewed and approved.",
                    "close_information": {
                        # Supply the fields your close_complaint tool requires.
                    }
                }
            ),
            config=config
        )

        print("RESUMED WORKFLOW:")
        print(result)


if __name__ == "__main__":
    asyncio.run(main())