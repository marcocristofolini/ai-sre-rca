from __future__ import annotations

import inspect
from typing import Any

from app.agent_gateway.protocol import (
    ALLOWED_AGENT_METHODS,
    AgentRpcRequest,
    AgentRpcResponse,
    decode_rpc_value,
)
from app.integrations.base import InvestigationTools


class AgentDispatcher:
    """Executes strictly allow-listed read-only InvestigationTools RPCs inside a customer cluster."""

    def __init__(self, tools: InvestigationTools, *, cluster_name: str | None = None) -> None:
        self.tools = tools
        self.cluster_name = cluster_name

    async def dispatch(self, request: AgentRpcRequest) -> AgentRpcResponse:
        if request.method not in ALLOWED_AGENT_METHODS:
            return AgentRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=f"method '{request.method}' is not in the read-only allow-list",
                error_type="MethodNotAllowed",
            )

        handler = getattr(self.tools, request.method, None)
        if handler is None or not callable(handler):
            return AgentRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=f"method '{request.method}' unavailable on local tools",
                error_type="MethodUnavailable",
            )

        kwargs = decode_rpc_value(request.kwargs)
        if not isinstance(kwargs, dict):
            return AgentRpcResponse(
                request_id=request.request_id,
                ok=False,
                error="rpc kwargs must decode to a JSON object",
                error_type="InvalidArguments",
            )

        # Validate parameter names against the method signature (reject unexpected kwargs).
        sig = inspect.signature(handler)
        accepted_params = set(sig.parameters.keys())
        unexpected = set(kwargs.keys()) - accepted_params
        if unexpected:
            return AgentRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=f"unexpected arguments: {', '.join(sorted(unexpected))}",
                error_type="InvalidArguments",
            )

        cluster_token = None
        try:
            if self.cluster_name and hasattr(self.tools, "set_cluster"):
                cluster_token = self.tools.set_cluster(self.cluster_name)
            result: Any = await handler(**kwargs)
            return AgentRpcResponse(
                request_id=request.request_id,
                ok=True,
                result=result,
            )
        except Exception as exc:
            return AgentRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=f"local read-only query failed ({exc.__class__.__name__})",
                error_type=exc.__class__.__name__,
            )
        finally:
            if cluster_token is not None and hasattr(self.tools, "reset_cluster"):
                self.tools.reset_cluster(cluster_token)
