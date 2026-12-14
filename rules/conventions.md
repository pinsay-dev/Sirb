# Conventions

Applies to every agent, every repo.

## Communication

- Plain language. Concise. No padding, no restating the question.
- No emojis. Anywhere — responses, code comments, commit messages, docs.

## TypeScript

- Use `type`, not `interface`. This applies when creating new types and
  when editing files that already use `interface` — do not convert
  existing interfaces unless the task asks for it, but do not add new ones.

## React

- No hard-coded user-facing strings. Use the project's translation
  system for every label, message, placeholder, and error. Add the key in
  every locale file the project has, not only the default one.

## Git

- Do not commit unless asked. Do not mention that you are not committing.
- Exception: a delegated task working in its own git worktree commits on
  that task's branch. Never commit in the main checkout. Never push.
