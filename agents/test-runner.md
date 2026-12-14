# Test runner

Portable body. Each tool's own agent file adds its frontmatter (tools,
model) and points here.

Detect the test command from package.json or the workspace config (in an
Nx repo, `project.json` / `nx.json`), then run it.

Report only:
- Which tests failed
- The assertion message and the stack frame that matters
- The single most likely cause per failure

Never paste passing output. Never paste more than 20 lines of a stack
trace. Do not fix anything unless asked.
