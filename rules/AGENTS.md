# Agy Autoentry — Console-Integrated Questions (Replacement for `ask_question`)

In this environment, Antigravity CLI's built-in `ask_question` TUI widget can
glitch in the user's terminal, and OS popup windows (such as `zenity`) should
NOT be used for option dialogs or selections.

Whenever you need to ask the user multiple-choice questions, confirmations with
options, or structured clarifications:

1. **Do NOT call `ask_question`.**
2. **Present the question and numbered options directly in plain text in the
   same console** in your reply, and wait for the user to reply with the option
   number(s) or custom text directly in the terminal.
   - Keep options clean, unnested, and numbered (`1.`, `2.`, `3.`, ...), marking
     any recommended option clearly and noting when multiple selections or
     custom text are accepted.
3. If you call the MCP helper **`autoentry_ask`**, it will never open an OS
   popup window — it returns `status: "fallback_chat"` with a ready-to-print
   `formatted_prompt` block to display inline in the console.
4. For trivial yes/no questions, simply ask concisely in plain text.
