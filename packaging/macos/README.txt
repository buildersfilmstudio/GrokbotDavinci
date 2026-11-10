Grokbot Davinci 0.7.0 for Peter's Mac
=====================================

Do this after the Neon relay function "resolve" has been updated to 0.7.0.
An older relay will reject this worker, because it no longer sends a two-hour session.

Steps:
1. Quit Grokbot Resolve Connector if it is open.
2. Double-click install.command (or run install.sh in Terminal).
3. Open DaVinci Resolve when you want to edit. The worker starts by itself and stops when Resolve quits. You do not renew a session.

The installer keeps your existing token, state database, session files, and
import/output folders. It only replaces the Python package and adds a LaunchAgent.

Flags (from Grokbot Resolve Connector Core.swift / Main.swift):
  --relay https://br-delicate-tooth-bejk4rk2-resolve.compute.c-9.us-east-2.aws.neon.tech
  --worker-id peters-mac
  --token-file ~/.grokbot-davinci/worker-token
  --allow-edits
  --state ~/.grokbot-davinci/edit-state/approvals.sqlite3
  --import-root ~/Desktop/Everblog
  --output-root ~/.grokbot-davinci/relink-backups

Unknown / not copied from a live LaunchAgent (none was in the repo):
  Additional import roots, if any were added later only on the Mac.
  A Resolve app installed somewhere other than /Applications/DaVinci Resolve/.
