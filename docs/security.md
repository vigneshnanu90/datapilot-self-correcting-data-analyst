# Security and privacy

- **Generated code** runs only in Docker, without network, credentials or Docker access. It has a non-root user, a read-only system, 384 MB memory, one CPU, 64 processes, 20 MB output and 60 seconds. Without Docker nothing runs.
- **Docker itself** is the boundary. Keep Docker Desktop updated. A flaw in the container runtime or kernel is not covered.
- **Uploads** are stored on the server, belong to one browser session and are deleted after 7 days. The cookie is HttpOnly and SameSite=Strict. Other sessions get 404. `DELETE /api/v1/session` removes everything earlier. The interface has no button for it.
- **The model** gets your question, column names, types, counts, date range, the plan and script, and calculated results by group, such as revenue by region. It never gets rows. Mail addresses, phone numbers and links in a question are removed first. Names that you type yourself are sent.
- **Personal columns** such as customer names, contacts, addresses and order numbers are recognised by header and content. They cannot be used as groups and their names are withheld. Recognition is a heuristic. Remove such columns before uploading if you do not need them.
- **Errors** from scripts are reduced to known words. Cell values are not repeated in messages or logs.
- **Text in a CSV or question** is treated as data. It cannot approve a result, because approval needs a clean independent calculation.
- The server is meant for one computer. Add HTTPS, sign-in, rate limits per address and backups before other people use it.
