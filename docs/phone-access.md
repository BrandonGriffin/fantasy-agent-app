# Phone access

Your PC runs the app; Tailscale lets your phone reach it from anywhere, over HTTPS, without
opening anything on your home network. Only devices signed in to your Tailscale account can
connect, so that sign-in is the app's login. Tailscale's Personal plan is free.

## 1. Build the web app and run everything on one port

```bash
cd web && npm run build              # writes web/dist
cd ../api && uv run serve-app        # API + web app on http://localhost:8000
```

`api/.env` needs `WEB_DIST=../web/dist` (see `.env.example`). Open http://localhost:8000 to check
it works before going further. Rebuild with `npm run build` after pulling web changes.

`serve-app` listens on localhost only; Tailscale forwards to it.

## 2. Install Tailscale on the PC and the phone

1. Install Tailscale on the PC from https://tailscale.com/download and sign in.
2. Install the Tailscale app on the phone and sign in with the same account.
3. In the admin console (https://login.tailscale.com/admin/dns), turn on MagicDNS and HTTPS
   certificates.

## 3. Share the app on your tailnet

On the PC, in PowerShell:

```powershell
tailscale serve --bg 8000
```

It prints an address like `https://your-pc.your-tailnet.ts.net`. Open it on the phone (with the
Tailscale app connected), go to Leaderboards, and use Share > Add to Home Screen. The `--bg`
setting persists across restarts; `tailscale serve status` shows it and `tailscale serve reset`
turns it off.

## 4. Keep it running while you're away

Start the app when you log in:

```powershell
schtasks /Create /TN "Fantasy Agent" /SC ONLOGON /TR "cmd /c cd /d E:\Development\fantasy-agent-app\api && uv run serve-app >> data\serve.log 2>&1"
```

Keep the PC from sleeping while plugged in:

```powershell
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
```

Windows updates can restart the PC; set it to sign in automatically, or pause updates for the
trip (Settings > Windows Update > Pause updates), so the login task starts the app again.

Before leaving, refresh `DRAFTKINGS_COOKIE` in `api/.env` so the weekly sync and the Sync button
keep working.
