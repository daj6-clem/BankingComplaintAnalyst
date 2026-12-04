from langchain.agents.middleware import AgentMiddleware, HumanInTheLoopMiddleware, wrap_model_call, ModelRequest, ModelResponse
from src.agent.auth.permissions import TOOL_PERMISSIONS, get_permissions
from typing import TypedDict

class AgentContext(TypedDict):
    user_id: str
    role: str


# LEAST PRIVILEGE AUTHORIZATION
class AuthorizationMiddleware(AgentMiddleware):
    async def awrap_model_call(self, request: ModelRequest, handler,) -> ModelResponse:
        user = request.runtime.context

        permissions = get_permissions(user["role"])

        allowed_tools = [
            tool for tool in request.tools 
            if (
                tool.name in TOOL_PERMISSIONS 
                and TOOL_PERMISSIONS[tool.name] 
                in permissions
            )
        ]

        modified_request = request.override(tools=allowed_tools)

        response = await handler(modified_request)

        return response

authorization_middleware = AuthorizationMiddleware()


# HUMAN IN THE LOOP APPROVAL
APPROVAL_REQUIREMENTS = {
    "record_approval_decision": {
        "allowed_decisions": ["approve", "reject"],
        "description": (
            "A human supervisor must review and approve or reject "
            "the analyst's complaint recommendation."
        ),
    }
}

human_approval_middleware = HumanInTheLoopMiddleware(interrupt_on=APPROVAL_REQUIREMENTS)