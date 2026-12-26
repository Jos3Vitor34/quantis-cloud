# Share image: design

**Date**: 2026-12-26 · **Type**: user-directed

## Problem

A link to the demo showed a screenshot of the interface from before the Night Ledger redesign: the
old serif face and a sign-in form cut in half. A link to the repository showed GitHub's generic card.
Nobody noticed when the redesign landed, because the image was a one-off screenshot with no source.

## Decision

- **A drawing, not a screenshot.** A feed shows the image at 330 to 550 px wide, where the text of a
  real page cannot be read. The image has one idea, the one of the landing page: a ledger in which
  entry 4413 repeats entry 4411. The flagged row crosses the whole width.
- **Night Ledger colours**, as in the README screenshots. The one exception is the flagged row, which
  uses the highlighter of the light theme: the dark one disappears at feed size.
- **The source is in the repository**, `docs/share-image/share-image.html`, with the commands that
  render it. It reads the faces from `frontend/node_modules`, so it needs `npm ci` and no network.
- **Two sizes from one source**: `frontend/public/og-image.png` (1200×630, the size `siteMeta.ts`
  declares) and `docs/share-image/github-social-preview.png` (1280×640, the size GitHub asks for).

## Limits

- GitHub has no API for the social preview: the owner uploads the file in the repository settings.
- LinkedIn keeps the old image for some days. Its Post Inspector fetches the page again.
