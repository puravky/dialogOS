from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_tavily import TavilySearch
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from typing import Annotated, Optional, TypedDict
from pydantic import SecretStr
from psycopg_pool import ConnectionPool
from backend.db import setup_sessions_table
from backend.utils import extract_text
from backend.rag import rag_registry
from dotenv import load_dotenv
import os

load_dotenv()

llm = ChatOpenAI(
    model="nvidia/nemotron-3-nano-30b-a3b:free",
    api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
    base_url="https://openrouter.ai/api/v1/",
    timeout=120,
    max_retries=2,
)

CHAT_SYSTEM_PROMPT = (
    "You are a helpful assistant with access to a web_search tool. "
    "When you use web_search, read the results and answer in your own words "
    "as a natural, flowing summary — like telling someone what's been going on, "
    "not like a formatted report. Do not use numbered lists, headers, or a "
    "'Source:' line after each point. Do not include URLs or links unless "
    "the user explicitly asks for a source. Never invent facts, events, or "
    "names that are not present in the tool output, and never copy long "
    "passages verbatim — write it as your own summary. "
    "If the results are thin or unclear, say so briefly rather than "
    "padding the answer with invented detail. "
    "You also have access to a retrieve_from_pdf tool when the user has uploaded "
    "a PDF document. Use it to answer questions about that document's contents."
)

web_search = TavilySearch(
    max_results=5,
    search_depth="fast",
    tavily_api_key=os.environ["TAVILY_API_KEY"],
)


class ChatState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


def _get_tools(config: RunnableConfig) -> list:
    """Build the active tool list for this request, adding the PDF retriever if loaded."""
    session_id: Optional[str] = config.get("configurable", {}).get("rag_session_id")
    tools = [web_search]
    if session_id and rag_registry.has(session_id):
        tools.append(rag_registry.get(session_id))
    return tools


def chat_node(state: ChatState, config: RunnableConfig):
    tools = _get_tools(config)
    has_pdf = len(tools) > 1
    pdf_note = (
        " You also have access to a retrieve_from_pdf tool. "
        "Use it whenever the user asks about the uploaded PDF document."
        if has_pdf else ""
    )
    return {
        "messages": [
            llm.bind_tools(tools).invoke(
                [SystemMessage(content=CHAT_SYSTEM_PROMPT + pdf_note), *state["messages"]]
            )
        ]
    }


def tools_node(state: ChatState, config: RunnableConfig):
    """Dynamically resolve the correct tool set before dispatch."""
    return ToolNode(
        _get_tools(config),
        handle_tool_errors=lambda e: f"Tool error: {e}",
    ).invoke(state)


pool = ConnectionPool(
    conninfo=os.environ["POSTGRES_DB_URI"],
    max_size=20,
    kwargs={"autocommit": True},
)

checkpointer = PostgresSaver(pool)
checkpointer.setup()

setup_sessions_table(pool)

graph = StateGraph(ChatState)
graph.add_node("chat_node", chat_node)
graph.add_node("tools", tools_node)
graph.add_edge(START, "chat_node")
graph.add_conditional_edges("chat_node", tools_condition, {"tools": "tools", END: END})
graph.add_edge("tools", "chat_node")

chatbot = graph.compile(checkpointer=checkpointer)


def generate_title(first_message: str) -> str:
    prompt = (
        "Summarize the following message into a short chat title, "
        "max 5 words, no quotes, no punctuation at the end:\n\n"
        f"{first_message}"
    )
    try:
        response = llm.invoke([HumanMessage(content=prompt)])
        title = extract_text(response.content).strip()
        return title[:40] if title else "New Chat"
    except Exception:
        return "New Chat"