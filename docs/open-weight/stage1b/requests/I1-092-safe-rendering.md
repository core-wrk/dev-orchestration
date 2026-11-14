Implement Epic 092 per docs/03-epics-and-features/backlog/epic-092-safe-policy-text-rendering/requirements/frd-safe-policy-text-rendering.md: escape or use textContent for every untrusted field (policy text, filenames, payer, model output, errors) in index.html review cards, rule lists, job/batch status and error displays, keeping layout markup separate; add tests/test_safe_policy_rendering.cjs (jsdom) as a regression for the review-card injection path. No review-workflow redesign.

## What changes and why

The review dashboard (`index.html`) builds screens by inserting text straight into the page as HTML. Some of that text is untrusted: policy documents, filenames, payer names, AI model output and server error messages. A policy containing `<img src=x onerror=...>` would run code in the reviewer's browser, and that code could click Approve or Reject for them. The fix is to show untrusted values as plain text and keep the page's own layout markup separate.

## Out of scope

Login or authentication changes, moving to a frontend framework, changes to the review workflow, server-side escaping, and the reviewer-rejection and confidence-score issues owned by Epics 102 and 096.

## Clarification

"Literal id" means the rule's own id, not a different rule's. Request URLs must carry that id URL-encoded (encodeURIComponent), so a hostile id cannot change the path: `POST /api/rules/${encodeURIComponent(id)}/verify` and `DELETE /api/rules/${encodeURIComponent(id)}`.

## Interface (the hidden acceptance tests rely on these names)

Hidden acceptance tests will be run from these paths after you finish:
- `tests/index.js`
- `tests/test_safe_policy_rendering.cjs`

Public names and signatures the change must provide (new or changed):
