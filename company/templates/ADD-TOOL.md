# Describe an AI command-line tool

A small company of AI agents wants to run the command-line tool `{bin}` without a person at the keyboard: one
prompt in, the answer printed, then exit. Below is what `{bin} --help` prints on this machine. Do not run anything
and do not create or change any file; only answer.

```text
{help}
```

Work out from the help:
- `headless`: the shell line that runs one prompt non-interactively with a chosen model. Use `{model}` for the
  model, `"$(cat {prompt_file})"` for the prompt text (or `{prompt_file}` if the tool reads a file), and start
  with `{bin} ` (or `cd {workdir} && {bin} ` when the tool needs to run inside the folder). Add the flag that lets
  it work without asking for permission, if the help shows one. End with ` < /dev/null` when it might wait for input.
- `version`: the command that prints its version, as a list of words.
- `signin`: the command that shows whether it is signed in, as a list of words, and `signed_in`: a regular
  expression that matches its output only when signed in. Leave both out if the help shows no such command.
- `models_list`: the command that lists the models it offers, as a list of words, and `models_pattern`: a Python
  regular expression with a named group `id` (and optionally `label`) matching one line of that list. Leave both
  out if the help shows no such command.
- `label`: the tool's name for people, at most 40 characters.

End your answer with exactly one fenced block:

```json
{"headless": "...", "version": ["{bin}", "--version"], "signin": ["..."], "signed_in": "...",
 "models_list": ["..."], "models_pattern": "...", "label": "..."}
```
