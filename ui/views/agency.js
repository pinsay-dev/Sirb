// Agency screen: an empty state in v1 (shown only when the agency module is on in company.yml).
import { render } from "../lib/html.js";
import { emptyState } from "../lib/components.js";

export async function view(root, ctx) {
  render(root, emptyState(ctx.t("stub.body")));
}
