# Browser automation

Read before any browser automation or visual testing task.

Status: the four problem areas below are ones I hit on real work. The
fixes under each are the standard technique, written by Claude — not yet
confirmed against what actually worked. Replace each with the real fix
next time it comes up, and delete this note once all four are confirmed.

## React synthetic events

Setting `input.value` directly does not fire React's `onChange`. The field
looks filled and the form state is empty.

- In Playwright, use `fill()` or `pressSequentially()`, not `evaluate()`
  assigning `.value`.
- In a console script, use the native setter from
  `HTMLInputElement.prototype`, then dispatch
  `new Event('input', { bubbles: true })`.

## Custom dropdowns

Options are usually rendered after the trigger is clicked, often in a
portal outside the component tree.

- Click the trigger, wait for the listbox or option to be visible, then
  click the option.
- Never use fixed timeouts. Wait on the element.

## File upload injection

A file input's value cannot be set from JavaScript.

- Use Playwright `setInputFiles()`. It works on hidden inputs too.
- For drag-and-drop zones with no reachable input, use the `filechooser`
  event, or dispatch a drop event carrying a `DataTransfer`.

## Screenshots and visual diff

- Use Playwright CLI for screenshots, not Chrome DevTools MCP. The image
  goes to disk instead of into context, which is far cheaper on tokens.
- Design comparison: Figma MCP for the reference, Pixelmatch for the diff.
