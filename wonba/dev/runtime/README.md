# {name}

A full-stack app built with WONBA: pages, a server with its own API and accounts, and a SQLite database.

## Run it
1. Install Node.js 22.5 or newer (https://nodejs.org).
2. In this folder: `node server.js` (or `npm start`).
3. Open http://127.0.0.1:3000/

The first account you create is the admin. Data is kept in `data/app.db` (keep this file to keep the data).

## Settings
- `PORT=8080 node server.js` - another port
- `HOST=0.0.0.0 node server.js` - accept other machines on your network
- `WONBA_DATA=/var/lib/myapp node server.js` - keep the database elsewhere

## Deploy
Any host that runs Node.js 22.5+ and keeps files on disk (a VPS, Render, Railway, Fly.io with a volume):
upload this folder, run `node server.js`, set PORT if the host asks, and keep `data/` on persistent storage.

## Files
- `index.html`, `*.css`, `*.js` - the pages (they call the API through `/wonba-api.js`)
- `server/api.js` - the API routes
- `server/schema.sql`, `server/migrations/*.sql`, `server/seed.sql` - the database
- `server.js`, `server/wonba-runtime.js` - the WONBA runtime (router, validation, accounts, sessions, roles)
