"""Resolve a relative line ('same as above but 1/2 in') against the previous line."""
from src import llm

_SCHEMA = {
    "type": "object",
    "properties": {"resolved_description": {"type": "string"}},
    "required": ["resolved_description"],
}
_SYSTEM = (
    "You resolve a relative line in a purchase request. You get the previous line's description and "
    "a relative line such as 'same as above but 1/2\"'. Return the full description of the new item: "
    "the previous description with only the changes the relative line states. Do not add details."
)


def resolve_relative(previous_description: str, relative_text: str) -> str:
    result = llm.converse_tool(
        _SYSTEM, f"Previous line: {previous_description}\nRelative line: {relative_text}",
        "resolved_line", "Return the resolved full description.", _SCHEMA, max_tokens=300)
    return str(result["resolved_description"]).strip()
