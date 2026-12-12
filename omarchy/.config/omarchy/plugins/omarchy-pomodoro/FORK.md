# FORK NOTES — omarchy-pomodoro (Aditya's local fork)

This directory is **not** the upstream plugin anymore. It is a locally maintained
fork, versioned inside `~/DOTfiles`. Any future `omarchy plugin` update or a
fresh copy from the store will **lose these fixes** — re-apply them, or diff
against the snapshot in `~/DOTfiles/omarchy/backups/omarchy-pomodoro-1.0.0-pristine/`.

## The bug this fixes

The widget is instantiated **once per monitor** (a bar surface exists per screen).
Each instance ran its own countdown and they synchronised by writing a JSON file
in `$XDG_RUNTIME_DIR`. Ownership was "whoever claims master", and any instance
that saw a different `masterId` would yield — with **no tie-break and no
recovery**. When a third bar surface appeared late (monitor wake / DPMS / KVM /
hotplug), the new instance claimed master, the old one yielded, and the new one
then yielded to the old one's last write. Result: **every instance non-master,
`state: running`, countdown frozen forever** until a mouse click.

Observed 2026-12-12: boot 07:50:19, timer auto-started 07:50:49, third bar
surface appeared 07:51:29, state file frozen at 07:51:31 with `timeLeft: 1458`
(24:18) for 2 hours.

## What changed

| Area | Before | After |
| :--- | :--- | :--- |
| Time source | `timeLeft -= 1` per QML tick | `endsAt` absolute deadline (epoch ms); seconds derived from it |
| Ownership | random claim, everyone may yield | total order on `seq`, ties broken by `instanceId`; exactly one winner |
| Recovery | none (click to revive) | watchdog takes over after 12 s without an owner heartbeat |
| Heartbeat | 1 file write/second | 5 s, master only |
| New instance | could start a **fresh 25:00** if the file had not loaded yet | waits up to 4 s for the state file, then resumes the real session |
| Session ended while shell was down | restored as frozen `running` | advances to the next phase, idle, **no chime, no screen lock** |

## Invariants (do not break these)

1. `endsAt` is the only source of truth while `state === "running"`.
2. Only `isMasterTimer === true` may call `finishSession()` (chime + lock + phase advance).
3. Any local action calls `publish()` → `seq + 1` → takes ownership. The previous
   owner yields because it reads a higher `seq`.
4. `incomingSeq < localSeq` → ignore. `incomingSeq === localSeq` → the smaller
   `instanceId` wins. Both sides apply the same rule, so they always agree.
5. `bootstrapFromShared()` must never treat "file not loaded yet" as "no session".

## State file schema

`$XDG_RUNTIME_DIR/omarchy-pomodoro-state.json` (runtime dir = cleared on reboot;
cross-reboot resume is intentionally not supported).

```json
{
  "seq": 128,                 // monotonic ownership counter
  "masterId": "inst_xxxx",    // current owner
  "issuedAt": 1797051994886,  // epoch ms of the write
  "phase": "work",
  "state": "running",          // idle | running | paused
  "endsAt": 1797053494886,     // 0 unless running
  "timeLeft": 1420,            // informational; mirrors derive from endsAt
  "totalSeconds": 1500,
  "completedSessions": 0,
  "longBreakInterval": 4,
  "progress": 0.053,
  "timeString": "23:40",
  "isBreak": false,
  "isRunning": true,
  "isPaused": false,
  "isIdle": false
}
```

Old keys are preserved, so `gamemode_toggle.sh` and `bin/omarchy-pomodoro` keep
working unchanged. New keys are additive (`seq`, `endsAt`, `issuedAt`).

## Verification

```bash
# force a late bar surface (the original trigger) without unplugging anything
hyprctl output create headless TEST
hyprctl output remove TEST

# inspect the live state
cat "${XDG_RUNTIME_DIR:-/run/user/1000}/omarchy-pomodoro-state.json"

# simulate a dead owner: the watchdog must take over within ~12 s
python3 -c "import json,time;p='${XDG_RUNTIME_DIR}/omarchy-pomodoro-state.json';d=json.load(open(p));d['seq']+=100;d['masterId']='inst_dead';json.dump(d,open(p,'w'))"

# shell restart mid-session must keep the deadline
omarchy-restart-shell   # refuses while the session is locked — unlock first

# QML errors
journalctl --user -t omarchy-shell -b | grep -i pomodoro
```

## Revert

```bash
cd ~/DOTfiles/omarchy/.config/omarchy/plugins/omarchy-pomodoro
cp -a ~/DOTfiles/omarchy/backups/omarchy-pomodoro-1.0.0-pristine/{BarWidget.qml,Model.js} .
omarchy-restart-shell
```

or restore the whole plugin:

```bash
cp -a ~/DOTfiles/omarchy/backups/omarchy-pomodoro-1.0.0-pristine/{BarWidget.qml,Panel.qml,Model.js,manifest.json} .
cp -a ~/DOTfiles/omarchy/backups/omarchy-pomodoro-1.0.0-pristine/bin/omarchy-pomodoro bin/
```
