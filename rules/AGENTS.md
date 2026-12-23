# Agy Autoentry — Replacement for `ask_question`

In this environment, Antigravity CLI's built-in `ask_question` TUI widget can
glitch in the user's terminal.

Whenever you need to ask the user multiple-choice questions, confirmations with
options, or structured clarifications:

1. **Do NOT call `ask_question`.**
2. Instead, call the MCP tool **`autoentry_ask`** (from the `autoentry` MCP
   server bundled with `agy-autoentry`), passing `questions` with the same
   `question`, `options`, and `is_multi_select` fields.
   - On Ubuntu desktop, `autoentry_ask` opens a clean native `zenity` dialog
     (single-select radiolist, multi-select checklist, automatic "Other" custom
     text input, or free-text entry) and returns the user's answers without
     touching the terminal TUI.
3. If `autoentry_ask` returns `status: "fallback_chat"` (e.g., headless SSH or
   `ask_ui: "chat_text"`), or if the MCP tool is unavailable, present the
   numbered options directly in plain text in your reply and wait for the user
   to answer.
4. For trivial yes/no questions, you may simply ask in plain text.
