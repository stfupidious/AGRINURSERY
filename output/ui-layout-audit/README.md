# AgriNursery layout audit screenshots

Representative rendered screens from the responsive layout audit. The API supplied the visible device state; no forms were submitted.

- Overview: 1920x1080, 1366x768, 1024x768, 768x1024, 430x932, and 320x720.
- Modules and dialogs: mobile screens at 375x812, with 3D nursery also at 1366x768; history at 320x720.
- DOM boundary checks covered all 12 routes at 375px and 1366px. The Overview was checked at all 12 requested viewport sizes.
- Tables retain horizontal scrolling within their table containers. Dialogs retain vertical scrolling within the viewport.

