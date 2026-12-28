# Sentinel Gate online

The online console runs independently of the Arduino. Its face matches are browser-reported classroom demonstrations. They never authorize hardware. The Windows controller has its own local credentials, recognition profiles, QR namespace and event database.

## Group access

Sign in with your own ChatGPT account. Each account starts with a separate workspace. The host clicks **Invite group** and shares the generated private link with teammates. The link works for 24 hours, or until another invite is generated. Existing group members keep access after the link expires. Use the selector to switch between groups.

The server checks membership on each request. Members can issue and revoke passes and see the shared activity. A QR code is usable once in that group during the chosen time window. QR images must be saved before closing the dialog. History contains the name and outcome of each online check. The browser processes camera frames locally and discards face profiles on refresh or sign-out.

## Local development

From this folder with Node.js 22.13 or later installed, run the following once in PowerShell.

```powershell
npm ci
npm run build
node --import ./scripts/sites-env.mjs ./node_modules/wrangler/bin/wrangler.js d1 execute DB --local --config dist/server/wrangler.json --persist-to .wrangler/state --file drizzle/0000_powerful_wild_child.sql
npm run dev -- --hostname 127.0.0.1
```

Open the development URL printed in the terminal. Local preview uses the starter's development sign-in and a separate D1 database. Use `npm run dev` on subsequent starts. The hosting project ID and account credentials are omitted. Production uses Sites-managed sign-in and a Cloudflare Worker with a D1 binding named `DB`. Do not expose local preview as a production service.

The browser uses the installed @vladmandic/face-api library and its models, jsQR, qrcode, and browser speech synthesis. The build copies vision assets and their license from the installed package.
