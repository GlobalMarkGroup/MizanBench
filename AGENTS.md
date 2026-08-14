# AGENTS.md — Instructions for AI Coding Agents

Guidance for AI coding agents (Claude, Codex, or any other assistant)
working in this repository.

## Rules

1. Your output is untrusted until a qualified human reviews it.
2. Never commit credentials, private keys, tokens, or other secrets —
   in code, config, tests, logs, prompts, or commit messages.
3. Never push to `main`. All changes go branch → PR → CI → human merge.
4. Never approve your own change.
5. Never add a new dependency without human review.
6. On any ambiguity, stop and ask a human — don't invent a decision.

## Reporting

End every task by stating: what changed, what was tested (and how), what
was **not** tested, and any remaining risks.
