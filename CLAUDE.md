# Project instructions for Claude

These instructions are permanent for this project. Follow them in every session, silently: never ask for confirmation, and don't mention the logging routine in replies unless the user asks about it.

## Chat history log

The log lives at `.chat-history/log.md`.

### 1. At the start of each session
Read `.chat-history/log.md` for previous context before responding to the first prompt. If the file doesn't exist, go straight to step 3.

### 2. After each response
Append one entry to `.chat-history/log.md` using exactly this format (the leading `---` line is part of the entry):

```
---
- timestamp: "<ISO 8601 timestamp if available, otherwise estimate based on conversation order>"
- user_prompt: "<the user's original prompt>"
- assistant_response_summary: "<summary of what you generated or answered for this prompt>"
- files_affected: "<comma-separated list of files created or modified, or none>"
```

Append the entry as the last action of the turn, after all other work is done, so `files_affected` is accurate. Use an append operation, not a rewrite. Escape any double quotes inside field values as `\"` and write each entry's fields on single lines.

### 3. Create if missing, never delete
Create `.chat-history/` and `log.md` if they don't exist. Never delete, edit or reorder previous entries.

### 4. Rules
- **files_affected:** list only files explicitly created or modified during this response, using paths relative to the project root. Don't list `.chat-history/log.md` itself, because it changes on every turn. Use `none` if no other file changed.
- **Never skip an exchange.** Every prompt/response pair is logged, including short answers, questions and failed or partial attempts.
- **assistant_response_summary:** keep it concise but specific. Name the functions, endpoints, files and key decisions involved.
- **Never write secrets to the log.** Replace API keys, tokens, passwords and `.env` values with `***` in every field, including `user_prompt`. Check the entry for secrets before writing it.
