Grokbot Davinci 0.9.2 for Peter's Mac
=====================================

New in 0.9.2:
  - The editing session has no time limit. It ends when you quit DaVinci Resolve.
    The worker tells the relay, so tools stop immediately instead of waiting on a timer.
  - You still do not click Renew in Grokbot Resolve Connector.

New in 0.9.1:
  - New edit kind fusion_comp: list a clip's Fusion comps, activate one by name, or delete
    one by name (never the last one). Working copies only.
  - sharpen: UnsharpMask now uses the documented Fusion input ids (XSize, Gain, Threshold;
    0.9.0 used a wrong name and failed). Input ids are checked against the live tool.
  - sharpen cleans up after a failure: it re-activates the previous comp and deletes the
    partial one, and says so if it could not. With several comps on a clip, pass
    restore_comp (Resolve has no read for the active comp).
  - The fusion read now also returns comp_names and comp_count.


New in 0.9.0 (clip-level editing on working copies, Resolve 21.1/21.2 API):
  - Edit kinds: sharpen (Fusion Sharpen/UnsharpMask, optional mask), effect (add/remove/
    enable Fusion/OFX/audio effects), fades, audio (volume, pan, pitch, voice isolation,
    dialogue leveler), transition, speed, trim, move, delete_clips, clip (enable, color,
    name, flag), clip_props (crop, flip, composite, resize filter...), grade (copy grade
    or apply a DRX), normalize (experimental).
  - Read domains: api_probe, effects, item, grade (nodes + CDL), frame (a JPEG you can
    look at), thumbnails (contact sheet); disabled clips and track enabled/locked state
    in the inventory.
  - Everything runs only on a registered working copy; originals are never touched.
  - These are new and were tested against simulated Resolve objects only. The first run
    should be api_probe, then one clip checked with the frame read.
The Neon relay function "resolve" is updated to 0.9.2 separately; it must be on 0.9.2
to record the session ending when Resolve quits. An older relay still works; the worker
ignores a missing presence route. 0.9.1 is still required for fusion_comp and restore_comp.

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
