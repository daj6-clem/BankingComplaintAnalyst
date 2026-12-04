import asyncio
from pathlib import Path
import sys

from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field
from typing import Optional
from src.mcp.mcp_server import get_complaint_evidence, search_policy
from src.mcp.mcp_schemas import PolicyFilters
from langchain.agents.structured_output import ToolStrategy
from langgraph.checkpoint.memory import InMemorySaver
from src.agent.approval import build_approval_middleware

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

class InvestigationAnalysis(BaseModel):
    complaint_classification: str
    investigation_summary: str

    findings: list[str] = []
    evidence_gaps: list[str] = []
    policy_mismatches: list[str] = []

    recommendation: str
    recommendation_rationale: str
    confidence_score: float = Field(ge=0.0, le=1.0)

class InvestigationOutput(BaseModel):
    complaint_id: str
    investigation_id: str

    complaint_classification: str
    investigation_summary: str

    evidence_reviewed: list[EvidenceReference] = []
    policy_documents_reviewed: list[PolicyReference] = []

    findings: list[str] = []
    evidence_gaps: list[str] = []
    policy_mismatches: list[str] = []

    recommendation: str
    recommendation_rationale: str
    confidence_score: float = Field(ge=0.0, le=1.0)

    recommendation_id: Optional[str] = None
    case_note_id: Optional[str] = None
    review_request_id: Optional[str] = None

    investigation_status: str
    errors: list[str] = []

client = MultiServerMCPClient(
    {
        "mcp": {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "src.mcp.mcp_server"]
        }
    }
)

model = ChatOllama(model="qwen3.5:9b", temperature = 0, keep_alive="60m", reasoning = False, num_predict = 512)
structured_model = model.with_structured_output(InvestigationOutput)


async def build_investigation_agent():
    tools = await client.get_tools()


    agent_tool_names = [
        "create_recommendation",
        "create_case_note",
        "request_approval"
    ]

    agent_tools = [
        tool for tool in tools
        if tool.name in agent_tool_names
    ]
    

    agent = create_agent(
        model = model,
        tools = agent_tools,
        system_prompt = """
            You are a complaint investigation agent.

            Process:
            1. Call create_recommendation.
            2. Call create_case_note.
            3. Call request_approval.
            4. Collect results of all three tool calls.

            Rules:
            - Use only retrieved evidence.
            - Call each tool once.
            - Never invent facts or policy.
            - If evidence is missing, clearly state that.
            - Do not approve recommendations.
            - Do not narrate actions or reasoning.
            - Exclude documents with low relevancy from policy_documents_reviewed.
            - Keep reasoning concise.
            - Never assume a fee is incorrect unless evidence proves it.
            - Do not provide long narratives.
            - If a tool fails, record the error and continue where safe.
            - When policy search returns a complaint type that does not match evidence, acknowledge the mismatch instead of applying the policy.
        """
#        response_format = ToolStrategy(InvestigationOutput)
    )

    return agent, tools

async def run_investigation(complaint_id: str, investigation_id: str):
    evidence = get_complaint_evidence(complaint_id)

    complaint = evidence["data"]["complaint"]
    complaint_text = complaint["complaint_text"]
    category = complaint["category"]
    query = f"{category} {complaint_text}"

    search_results = search_policy(query = query, filters = PolicyFilters(complaint_type=category), top_k = 5)
    
    
    agent, tools = await build_investigation_agent()

    response = await agent.ainvoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": f"""
                    Investigate policy for complaint {complaint_id}.
                    Evidence: {evidence}
                    Policy Documents: {search_results}

                    Investigation ID: {investigation_id}

                    Use the complaint evidence to summarize the case.

                    Use policy documents to make a recommendation.

                    Save the recommendation using the
                    create_recommendation tool.

                    Make a case note using create_case_note.

                    Request approval using request_approval.

                    Return the results of all tool calls.
                    """
                }
            ]            
        }
    )

    agent_results = []

    for message in response["messages"]:
        if isinstance(message, AIMessage) and message.content:
            agent_results.append(message.content)

        elif message.type == "tool":
            agent_results.append({
                "tool": message.name,
                "result": message.content
            })

    investigation_output = await structured_model.ainvoke(
        f"""
        Generate an InvestigationOutput using the following information.

        Complaint ID:
        {complaint_id}

        Investigation ID:
        {investigation_id}

        Complaint Evidence:
        {evidence}

        Policy Documents:
        {search_results}

        Agent Execution Results:
        {agent_results}

        Requirements:
        - Use only the supplied evidence and execution results.
        - Do not invent facts or policy.
        - Exclude irrelevant policy documents.
        - Preserve tool-generated identifiers exactly.
        - Record tool failures in errors.
        - Do not claim approval has been granted.
        """
    )

    print(investigation_output.model_dump_json(indent = 2))

    print("\nInvestigation complete.")
    print("Recommendation:", investigation_output.recommendation)
    print("Rationale:", investigation_output.recommendation_rationale)
    print("Status:", investigation_output.investigation_status)

    return investigation_output

if __name__ == "__main__":
    result = asyncio.run(
        run_investigation(complaint_id = "CMP004", 
                          investigation_id="INV004")
    )