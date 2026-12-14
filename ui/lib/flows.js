// "How it works" on the live floor (views/floor.js): the four flows of the old dashboard
// (company/lib/dashboard.html FLOWS), as data. A step is [from, to, file, gate]:
//   from, to  agent ids of views/floor.js (ui/lib/holo.js): "ceo", "orchestrator", a role ("pm", "lead",
//             "db-architect" …) or "crew:<agency role>" (the media agency's crew, drawn only when the agency module is on).
//             from === to: the agent works alone (no arc).
//   file      what the work folder shows (a file or folder name, never translated), or null
//   gate      true when the step waits for the CEO's decision
// Captions are i18n keys: flows.<flow>.name, flows.<flow>.<n>.title and flows.<flow>.<n>.text (n from 1).
export const FLOWS = {
  feature: [
    ["ceo", "orchestrator", "REQUEST.md", false],
    ["orchestrator", "pm", "SPEC.md", false],
    ["pm", "ceo", "SPEC.md", true],
    ["orchestrator", "lead", "PLAN.md", false],
    ["lead", "db-architect", "PLAN.md", false],
    ["lead", "builder", "tasks/T01.md", false],
    ["lead", "qa", "QA-PLAN.md", false],
    ["builder", "lead", "T01.status.md", false],
    ["lead", "reviewer", "git diff", false],
    ["reviewer", "lead", "REVIEW-feature.md", false],
    ["lead", "qa", "QA.md", false],
    ["qa", "devops", "RELEASE.status.md", true],
    ["devops", "media", "handoffs/", false],
    ["orchestrator", "ceo", "RUNS.md", false],
  ],
  small: [
    ["ceo", "orchestrator", "REQUEST.md", false],
    ["orchestrator", "ceo", null, true],
    ["orchestrator", "builder", "tasks/T01.md", false],
    ["builder", "orchestrator", "T01.status.md", false],
    ["orchestrator", "orchestrator", null, false],
    ["orchestrator", "reviewer", "review-T01.md", false],
    ["reviewer", "orchestrator", "STATUS.md", false],
    ["orchestrator", "devops", null, false],
    ["orchestrator", "ceo", "RUNS.md", false],
  ],
  bug: [
    ["qa", "qa", "QA-BUG-01.md", false],
    ["orchestrator", "lead", "tasks/T07b.md", false],
    ["lead", "builder", "tasks/T07b.md", false],
    ["builder", "lead", "T07b.status.md", false],
    ["lead", "builder", "tasks/T07b.md", false],
    ["builder", "lead", "RUNS.md", false],
    ["lead", "reviewer", "REVIEW-fix.md", false],
    ["lead", "devops", null, false],
    ["qa", "qa", "QA-BUG-01.md", false],
    ["orchestrator", "ceo", "RUNS.md", false],
  ],
  // The media flow with the agency's crew (agency module on).
  media: [
    ["devops", "media", "handoffs/", false],
    ["media", "crew:producer", "brief/", false],
    ["crew:producer", "crew:creative-director", "storyboard.md", false],
    ["crew:creative-director", "ceo", "storyboard.md", true],
    ["crew:creative-director", "crew:writer", "script.en.md", false],
    ["crew:writer", "crew:fact-checker", "fact-check.md", false],
    ["crew:fact-checker", "crew:recorder", "recordings/", false],
    ["crew:recorder", "crew:audio", "captions.srt", false],
    ["crew:audio", "crew:motion-builder", "compositions/", false],
    ["crew:motion-builder", "crew:motion-builder", "out/*.mp4", false],
    ["crew:motion-builder", "crew:qc", "QC.md", false],
    ["crew:qc", "ceo", null, true],
    ["ceo", "crew:publisher", null, false],
    ["crew:publisher", "crew:producer", "STATUS.md", false],
  ],
  // The same flow when the agency module is off: media does the work at its own desk.
  mediaShort: [
    ["devops", "media", "handoffs/", false],
    ["media", "media", "storyboard.md", false],
    ["media", "ceo", "storyboard.md", true],
    ["media", "media", "out/*.mp4", false],
    ["media", "ceo", null, true],
    ["ceo", "media", "STATUS.md", false],
  ],
};

// The flow picker's order. "media" is listed only when media is hired or the agency module is on; it plays
// FLOWS.media when the agency module is on, else FLOWS.mediaShort (same keys prefix: flows.media / flows.mediaShort).
export const FLOW_ORDER = ["feature", "small", "bug", "media"];

// The agency's crew agents, in the order they are drawn (agency/roles/*.md names).
export const CREW = ["producer", "creative-director", "writer", "localizer", "fact-checker", "recorder", "audio",
  "motion-builder", "qc", "publisher"];
