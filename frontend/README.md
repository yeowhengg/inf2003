# Disease Wiki frontend

Minimal HTML/CSS/vanilla JS, served by FastAPI at `/wiki` (static files at `/static`). No npm install, bundler, or separate frontend server.

- `index.html` is the document shell and includes a reusable `<template>` for disease rows.
- `styles.css` uses greyscale styling with responsive layouts.
- `app.js` creates the home, A–Z catalog and detail pages by calling `/api/diseases`.

Hash links such as `#/browse?letter=M` and `#/disease/3` allow sharing a specific view. All database text is inserted with `textContent` rather than unsafe HTML interpolation.
