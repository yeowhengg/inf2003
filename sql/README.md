# Relational dataset (PostgreSQL)

`disease_wiki.sql` is the team's original PostgreSQL 18 full database dump. It is **not** a portable data-only SQL import: the dump starts with `DROP DATABASE disease_wiki`, creates a new database with a Windows-specific locale, and uses `\connect` and ownership commands. **Do not run it against an existing populated database**.

If the team's PostgreSQL instance is already set up, no import is necessary. The backend connects by default to the original development database using `postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki`. Override with `DATABASE_URL` as described in `../README.md`.
