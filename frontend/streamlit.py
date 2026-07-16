import sys
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st
from backend.main import chatbot, pool, generate_title
from backend.utils import extract_text
from backend.db import create_session, touch_session, list_sessions
from backend.rag import build_rag_tool, rag_registry
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

st.set_page_config(page_title="dialogOS", layout="wide")

# ---------- session state bootstrap ----------
if "thread_id" not in st.session_state:
    st.session_state["thread_id"] = str(uuid.uuid4())
if "is_new_thread" not in st.session_state:
    st.session_state["is_new_thread"] = True
if "owner_session_id" not in st.session_state:
    st.session_state["owner_session_id"] = str(uuid.uuid4())


def get_config() -> RunnableConfig:
    return RunnableConfig(
        configurable={
            "thread_id": st.session_state["thread_id"],
            "rag_session_id": st.session_state["owner_session_id"],
        },
    )


def load_thread_history(thread_id: str) -> list:
    """Pull message history from the checkpointer."""
    state = chatbot.get_state(RunnableConfig(configurable={"thread_id": thread_id}))
    return state.values.get("messages", []) if state else []


def should_render_message(message) -> bool:
    """Show only user messages and non-empty assistant text (no tool chatter)."""
    return getattr(message, "type", "") != "tool" and bool(
        extract_text(getattr(message, "content", None)).strip()
    )


def assistant_text_stream(response_stream):
    """Yield only visible assistant text chunks from the streamed graph output."""
    for message_chunk, _metadata in response_stream:
        if getattr(message_chunk, "type", "") == "tool":
            continue
        text = extract_text(getattr(message_chunk, "content", None)).strip()
        if text:
            yield text


def switch_to_thread(thread_id: str):
    st.session_state["thread_id"] = thread_id
    st.session_state["is_new_thread"] = False


def start_new_chat():
    st.session_state["thread_id"] = str(uuid.uuid4())
    st.session_state["is_new_thread"] = True


@st.cache_data(ttl=5)
def get_cached_sessions(owner_session_id: str) -> list:
    return list_sessions(pool, owner_session_id)


# ---------- sidebar ----------
with st.sidebar:
    st.title("dialogOS")
    st.button(":material/edit_square: New Chat", on_click=start_new_chat, use_container_width=True)
    st.divider()

    st.subheader(":material/picture_as_pdf: Document")
    uploaded_file = st.file_uploader(
        "Upload a PDF to chat with it",
        type=["pdf"],
        label_visibility="collapsed",
        key="pdf_uploader",
    )

    rag_sid = st.session_state["owner_session_id"]
    if uploaded_file is not None:
        if st.session_state.get("_last_pdf_name") != uploaded_file.name:
            with st.spinner("Reading and indexing PDF…"):
                try:
                    build_rag_tool(rag_sid, uploaded_file.getvalue())
                    st.session_state["_last_pdf_name"] = uploaded_file.name
                    st.session_state["_pdf_error"] = None
                except Exception as exc:
                    st.session_state["_pdf_error"] = str(exc)
                    st.session_state["_last_pdf_name"] = None

        if st.session_state.get("_pdf_error"):
            st.error(f"Failed to index PDF: {st.session_state['_pdf_error']}")
        else:
            st.success(f"✅ **{uploaded_file.name}** indexed — ask me anything about it!")
    elif st.session_state.get("_last_pdf_name"):
        rag_registry.remove(rag_sid)
        st.session_state["_last_pdf_name"] = None

    st.divider()
    st.subheader(":material/history: Recent Chats")

    for session in get_cached_sessions(st.session_state["owner_session_id"]):
        is_active = session["thread_id"] == st.session_state["thread_id"]
        st.button(
            ("● " if is_active else "") + session["title"],
            key=f"thread_{session['thread_id']}",
            on_click=switch_to_thread,
            args=(session["thread_id"],),
            use_container_width=True,
        )


# ---------- main chat area ----------
history = load_thread_history(st.session_state["thread_id"])

for message in history:
    if should_render_message(message):
        role = "user" if message.type == "human" else "assistant"
        st.chat_message(role).write(extract_text(message.content))

user_input = st.chat_input("Ask anything…")

if user_input:
    config = get_config()
    thread_id = st.session_state["thread_id"]

    st.chat_message("user").write(user_input)

    if st.session_state["is_new_thread"]:
        create_session(pool, st.session_state["owner_session_id"], thread_id, generate_title(user_input))
        st.session_state["is_new_thread"] = False
    else:
        touch_session(pool, st.session_state["owner_session_id"], thread_id)

    with st.chat_message("assistant"):
        st.write_stream(assistant_text_stream(
            chatbot.stream(
                {"messages": [HumanMessage(content=user_input)]},
                config=config,
                stream_mode="messages",
            )
        ))

    get_cached_sessions.clear()
    st.rerun()