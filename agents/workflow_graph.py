"""
agents/workflow_graph.py
LangGraph multi-agent workflow:
  Orchestrator → TelemetryAgent → DeviationAgent → RCAAgent → CorrectiveAgent
                                                          ↘ EscalationAgent
followed by Memory Update.

This builds a real StateGraph using langgraph; each node updates a shared
TypedDict state.  Nodes are intentionally fast / deterministic; LLM calls
are isolated in the RCA + Conversational nodes.
"""
from typing import TypedDict, Annotated, Any
import operator

from langgraph.graph import StateGraph, END

from services.llm_service import chat as llm_chat
from services.chromadb_service import retrieve
from utils.logger import get_logger

log = get_logger(__name__)


class APEAState(TypedDict, total=False):
    # observation
    event: dict
    deviation: dict | None
    # reasoning
    rca: dict
    # action plan
    actions: list[dict]
    # outputs
    citations: list[dict]
    # bookkeeping
    logs: Annotated[list[str], operator.add]
    escalate: bool
    severity: str


# ---- Nodes ----------------------------------------------------------------

def telemetry_node(state: APEAState) -> APEAState:
    e = state.get("event") or {}
    return {"logs": [f"telemetry_observed:{e.get('metric')}={e.get('value')}"]}


def deviation_node(state: APEAState) -> APEAState:
    dev = state.get("deviation")
    if not dev:
        return {"logs": ["no_deviation"]}
    return {
        "severity": dev.get("severity", "low"),
        "escalate": dev.get("severity") in ("high", "critical"),
        "logs": [f"deviation_classified:{dev.get('severity')}@{dev.get('confidence_score')}"],
    }


def rca_node(state: APEAState) -> APEAState:
    dev = state.get("deviation") or {}
    ev = state.get("event") or {}
    metric = dev.get("metric") or ev.get("metric", "")
    plant, line = dev.get("plant") or ev.get("plant", ""), dev.get("line") or ev.get("line", "")

    # 1) RAG retrieval
    rag_q = f"root cause analysis for {metric} deviation on {plant} {line}"
    hits = retrieve(rag_q, k=5)
    context_blob = "\n---\n".join(h["text"] for h in hits) if hits else "(no SOPs indexed)"

    # 2) LLM hypothesis generation
    prompt = [
        {"role": "system", "content":
            "You are APEA's RCA agent. Produce a concise root cause analysis "
            "with 3 ranked hypotheses, each with a one-line justification "
            "and a recommended verification action. Respond in plain text."},
        {"role": "user", "content":
            f"Deviation:\n{dev}\n\nReference SOPs:\n{context_blob}\n\n"
            "Generate RCA now."},
    ]
    text = llm_chat(prompt, temperature=0.2, max_tokens=600)

    rca = {
        "summary": text,
        "method": "rag+llm",
        "confidence": min(0.5 + 0.1 * len(hits), 0.95),
    }
    citations = [{"filename": h["metadata"].get("filename"),
                  "score": h["score"]} for h in hits]
    return {"rca": rca, "citations": citations,
            "logs": [f"rca_generated:{len(hits)}_citations"]}


def corrective_node(state: APEAState) -> APEAState:
    dev = state.get("deviation") or {}
    sev = dev.get("severity", "low")
    actions: list[dict] = []
    if sev in ("medium", "high", "critical"):
        actions.append({"type": "create_ticket",
                        "system": "jira", "priority": sev})
        actions.append({"type": "notify",
                        "channel": "in_app",
                        "subject": f"Deviation on {dev.get('plant')}/{dev.get('line')}"})
    if sev in ("high", "critical"):
        actions.append({"type": "create_ticket",
                        "system": "servicenow", "priority": sev})
    return {"actions": actions,
            "logs": [f"corrective_actions:{len(actions)}"]}


def escalation_node(state: APEAState) -> APEAState:
    if state.get("escalate"):
        return {"logs": ["escalation_triggered:email+ticket"]}
    return {"logs": ["no_escalation"]}


def memory_node(state: APEAState) -> APEAState:
    # In production we'd persist to ai_conversations / vector store here.
    return {"logs": ["memory_updated"]}


# ---- Conditional edges ----------------------------------------------------

def _route_after_deviation(state: APEAState) -> str:
    return "rca" if state.get("deviation") else "memory"


def _route_after_corrective(state: APEAState) -> str:
    return "escalation" if state.get("escalate") else "memory"


# ---- Graph build ----------------------------------------------------------

_graph = None


def _build():
    g = StateGraph(APEAState)

    # Node names must not conflict with state keys
    g.add_node("telemetry", telemetry_node)
    g.add_node("deviation_agent", deviation_node)
    g.add_node("rca_agent", rca_node)
    g.add_node("corrective", corrective_node)
    g.add_node("escalation", escalation_node)
    g.add_node("memory", memory_node)

    g.set_entry_point("telemetry")

    g.add_edge("telemetry", "deviation_agent")

    g.add_conditional_edges(
        "deviation_agent",
        _route_after_deviation,
        {
            "rca": "rca_agent",
            "memory": "memory",
        },
    )

    g.add_edge("rca_agent", "corrective")

    g.add_conditional_edges(
        "corrective",
        _route_after_corrective,
        {
            "escalation": "escalation",
            "memory": "memory",
        },
    )

    g.add_edge("escalation", "memory")
    g.add_edge("memory", END)

    return g.compile()

def get_graph():
    global _graph
    if _graph is None:
        _graph = _build()
    return _graph


def run(event: dict, deviation: dict | None) -> dict:
    """Execute the full LangGraph workflow for a single event."""
    graph = get_graph()
    final = graph.invoke({"event": event, "deviation": deviation, "logs": []})
    return final
