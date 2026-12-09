"""Amazon Bedrock Converse wrapper (tool use) with running token/latency totals.

Credentials come from the default boto3 chain; nothing credential-related is printed or logged.
"""
from dataclasses import dataclass

import boto3

from src import config


class LLMError(RuntimeError):
    pass


@dataclass
class UsageTracker:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0

    def record(self, response: dict) -> None:
        usage = response.get("usage", {})
        self.calls += 1
        self.input_tokens += int(usage.get("inputTokens", 0))
        self.output_tokens += int(usage.get("outputTokens", 0))
        self.latency_ms += int(response.get("metrics", {}).get("latencyMs", 0))

    def snapshot(self) -> "UsageTracker":
        return UsageTracker(self.calls, self.input_tokens, self.output_tokens, self.latency_ms)

    def minus(self, other: "UsageTracker") -> "UsageTracker":
        return UsageTracker(self.calls - other.calls, self.input_tokens - other.input_tokens,
                            self.output_tokens - other.output_tokens, self.latency_ms - other.latency_ms)

    def as_dict(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "latency_ms": self.latency_ms}


USAGE = UsageTracker()  # running totals for the whole process
_client = None


def _get_client():
    global _client
    if _client is None:
        _client = boto3.client("bedrock-runtime", region_name=config.aws_region())
    return _client


def converse_tool(system: str, user_text: str, tool_name: str, description: str,
                  schema: dict, max_tokens: int = 4000, attempts: int = 2) -> dict:
    """Force the model to answer through one tool and return the tool input as a dict."""
    request = dict(
        modelId=config.bedrock_model_id(),
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": user_text}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
        toolConfig={
            "tools": [{"toolSpec": {"name": tool_name, "description": description,
                                    "inputSchema": {"json": schema}}}],
            "toolChoice": {"tool": {"name": tool_name}},
        },
    )
    last_error = "no tool call returned"
    for _ in range(attempts):
        response = _get_client().converse(**request)
        USAGE.record(response)
        for block in response.get("output", {}).get("message", {}).get("content", []):
            tool_use = block.get("toolUse")
            if tool_use and tool_use.get("name") == tool_name and isinstance(tool_use.get("input"), dict):
                return tool_use["input"]
        last_error = f"no tool call returned (stopReason={response.get('stopReason')})"
    raise LLMError(last_error)
