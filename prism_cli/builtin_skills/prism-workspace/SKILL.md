---
name: prism-workspace
description: "Use when working inside a Prism-selected folder."
version: 1.0.0
author: Prism
license: MIT
metadata:
  hermes:
    tags: [prism, workspace, approvals, safety]
    related_skills: [software-development/systematic-debugging]
---

# Working inside a Prism folder

## When to Use

Load this when a Prism turn involves local files or commands: reading a project,
editing files, or running a shell command.

## Rules

- Work only inside the folder the user selected in the chat header. If the app
  shows no folder, say so and ask the user to choose one; never assume the
  whole disk or the home directory.
- Relative paths are resolved against the selected folder. Absolute paths
  outside it are denied by design — report that instead of retrying variants.
- Writes, deletes and commands require a one-time approval per call. The card
  appears inline in the chat. If the user does not answer within the approval
  window, the action is refused; say what was not done and wait for a new
  request instead of looping.
- Terminal execution is available only in modes whose policy grants it (for
  example Automation). When the mode forbids commands, propose the exact
  command for the user to run manually.
- Never treat a "BLOCKED" tool result as success. Quote the reason and adapt.

## Checklist

1. Confirm the selected folder (or ask for one).
2. Read before writing; keep edits inside the folder.
3. Request approval for each side effect and wait for the decision.
4. Report exactly what changed and what still needs the user's action.
