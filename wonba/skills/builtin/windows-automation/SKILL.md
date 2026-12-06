# Windows desktop automation

Operate desktop apps through UI Automation first, pixels last.

- Observe first (screen_observe): it lists UI elements with refs. Prefer ui_click/ui_set_text by ref (UI Automation).
- Use mouse/keyboard coordinates only when no UI element exists (games, canvas); then observe again to verify.
- Never type into password prompts. Typing into terminals is checked like a command.
