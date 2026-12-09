"""Route a run through its stages with LangGraph.

The graph holds no state of record and uses no checkpointer: it starts from the
snapshot, and the workflow in the domain decides where each step leads.
"""

from collections.abc import Awaitable, Callable, Hashable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.modules.execution.domain.snapshot import RunSnapshot
from app.modules.execution.domain.types import RunStatus, Stage

# Far more steps than the repair budget allows, so only a bug reaches it.
RECURSION_LIMIT = 200

type Advance = Callable[[RunSnapshot], Awaitable[RunSnapshot]]


class GraphState(TypedDict):
    """What passes between nodes: only the latest snapshot."""

    snapshot: RunSnapshot


class RunGraph:
    """One node per stage; each runs its stage and the snapshot picks the next."""

    def __init__(self, advance: Advance) -> None:
        self.advance = advance
        builder = StateGraph(GraphState)
        routes: dict[Hashable, str] = {stage.value: stage.value for stage in Stage}
        routes[END] = END
        builder.add_conditional_edges(START, self._route, routes)
        for stage in Stage:
            builder.add_node(stage.value, self._node)
            builder.add_conditional_edges(stage.value, self._route, routes)
        self.graph = builder.compile()

    async def run(self, snapshot: RunSnapshot) -> RunSnapshot:
        """Advance the run until it stops running: done, waiting or released."""
        state = await self.graph.ainvoke(
            {"snapshot": snapshot}, {"recursion_limit": RECURSION_LIMIT}
        )
        result: RunSnapshot = state["snapshot"]
        return result

    async def _node(self, state: GraphState) -> GraphState:
        return {"snapshot": await self.advance(state["snapshot"])}

    @staticmethod
    def _route(state: GraphState) -> str:
        snapshot = state["snapshot"]
        if snapshot.status is not RunStatus.RUNNING or snapshot.stage is None:
            return str(END)
        return snapshot.stage.value
