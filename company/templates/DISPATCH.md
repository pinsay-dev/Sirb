# Dispatched run: {role}

Started by: the dispatcher of {product} on {machine}, {when} (dispatch {dispatch}). No person started this run.
Why: {why}
Item: {item}{work_line}

{what}

Do exactly one run, as your role file says:
1. Read your role file and this product's overlay (named above), then your desk (`company item show {item}`) and,
   when there is one, the work folder.
2. Do the one job above. Record state with the commands (COMPANY.md § Recorded state): the dispatcher reads only
   the recorded state and the Run log, never your transcript.
3. If something needs the CEO, ask (`company ask ceo "<the decision needed>" --item {item}`) and end the run; never
   wait for an answer inside it. The CEO reads the console, not your run: put the full questions in the ask
   (several: a numbered list, each with its default), never "explained in chat". When the CEO's answer is a
   question, reply with `company reply <d-id> "<reply>"`.
4. End the run the way your role ends one: {ending}

The CEO's gates (COMPANY.md § Limits) are unchanged: anything listed there still waits for the CEO. A run that ends
without recording anything goes to the CEO as stuck; a run that fails twice on this item stops the dispatcher for it.
