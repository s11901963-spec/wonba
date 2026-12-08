-- A whole site from WONBA Studio: its files (JSON, path -> content) served at /p/<id>/<path>; empty for a one-page site.
ALTER TABLE pages ADD COLUMN files TEXT NOT NULL DEFAULT '';
