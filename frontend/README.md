# Frontend

Plain HTML, CSS and JavaScript, served automatically by FastAPI on `/wiki`. Start from the project root: `python backend/main.py`. No npm, build tool, or separate frontend server.

Catalogue search includes a collapsible **Find and add a disease** panel. Database statistics and historical measurements use ordinary HTML tables. All interface code stays in the existing `app.js`; no frontend packages are needed.

Each disease page has **Download and import WHO statistics** under **Statistics and data coverage**. This downloads observations from WHO on the backend and imports them into the local statistics database. For unmapped diseases, expand **Find a WHO indicator**, search, review a result and choose **Download and import**. That link is saved in PostgreSQL for reuse. The server needs internet access to WHO; local measurement CSVs are not used by website imports.

**Edit disease** opens a form for the name, reference text, symptoms and transmission links. Save sends only changed fields to the PATCH endpoint; Cancel discards the form. **Delete disease** opens a confirmation before sending DELETE with the displayed DOID. A partial deletion shows **Retry statistics cleanup** instead of claiming every record was removed. All user-provided text is rendered through DOM text properties.

Each **Linked WHO indicators** entry has **Delete indicator**, Confirm and Cancel. Deletion removes that disease's association and observations, refreshes the page, and preserves other diseases' data. Failed cleanup remains visible under **Pending indicator cleanup**, including after reload. Default downloads respect removals; **Find a WHO indicator** can explicitly restore an indicator after cleanup completes.
