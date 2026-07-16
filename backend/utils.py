def extract_text(content):
    """Normalize LangChain message content across providers.
    Some models (OpenAI) return a plain string.
    Others (Gemini, Anthropic) return a list of content blocks."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return content.get("text", "") or content.get("content", "")
    if isinstance(content, list):
        return "".join(
            block.get("text", "") for block in content if isinstance(block, dict)
        )
    return ""