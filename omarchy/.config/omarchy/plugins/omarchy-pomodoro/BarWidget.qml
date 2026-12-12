import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui
import "Model.js" as Model

BarWidget {
  id: root
  moduleName: "omarchy-pomodoro"

  // Settings from shell.json
  readonly property int workMinutes: Model.parseDuration(setting("workMinutes", 25), 25, 1, 120)
  readonly property int shortBreakMinutes: Model.parseDuration(setting("shortBreakMinutes", 5), 5, 1, 60)
  readonly property int longBreakMinutes: Model.parseDuration(setting("longBreakMinutes", 15), 15, 1, 90)
  readonly property int longBreakInterval: Model.parseDuration(setting("longBreakInterval", 4), 4, 1, 12)
  readonly property bool autoStartBreaks: setting("autoStartBreaks", false)
  readonly property bool autoStartWork: setting("autoStartWork", false)
  readonly property bool soundEnabled: setting("soundEnabled", true)
  readonly property bool notifyEnabled: setting("notifyEnabled", true)
  readonly property bool showTimerInBar: setting("showTimerInBar", true)
  readonly property bool showIconInBar: setting("showIconInBar", true)
  readonly property bool showOnlyWhenRunning: setting("showOnlyWhenRunning", false)
  readonly property bool autoStartOnBoot: setting("autoStartOnBoot", true)
  readonly property string home: Quickshell.env("HOME")

  // Pomodoro State
  property string phase: Model.PHASE_WORK
  property string state: Model.STATE_IDLE
  property int completedSessions: 0
  property int totalSeconds: durationForPhase(Model.PHASE_WORK)
  property int timeLeft: totalSeconds

  // Absolute deadline of the running session (epoch ms; 0 when not running).
  // This, not a per-tick decrement, is the source of truth: every monitor
  // derives its display from it, so a missed tick (suspend, shell restart, a
  // frozen instance) can never silently lose or gain time.
  property double endsAt: 0

  readonly property string instanceId: "inst_" + Math.random().toString(36).substring(2, 9)

  // --- Ownership ------------------------------------------------------------
  // A bar surface exists per monitor, so this file runs once per screen. Only
  // one instance may count and write the shared state. `localSeq` is a total
  // order over writes: the highest seq wins, ties are broken by instanceId, so
  // exactly one owner exists and a user action on any monitor (which publishes
  // the next seq) cleanly takes ownership from the previous owner.
  property bool isMasterTimer: false
  property int localSeq: 0
  property double lastAdopt: Date.now()
  property double lastWrite: 0
  property bool syncingFromShared: false
  property bool graceNotified: false

  // A live owner republishes at least this often; a silent one is presumed dead
  // after `takeoverAfterMs` and the remaining instances elect a new owner.
  readonly property int heartbeatMs: 5000
  readonly property int takeoverAfterMs: 12000

  readonly property bool isRunning: state === Model.STATE_RUNNING
  readonly property bool isPaused: state === Model.STATE_PAUSED
  readonly property bool isIdle: state === Model.STATE_IDLE
  readonly property real progress: Model.calcProgress(timeLeft, totalSeconds)
  readonly property string timeString: Model.formatTime(timeLeft)
  readonly property string iconString: Model.phaseIcon(phase)
  readonly property string phaseName: Model.phaseTitle(phase)

  // Visibility: permanently visible on the top bar
  visible: true

  // Label for horizontal bar
  readonly property string barLabel: {
    var parts = []
    if (showIconInBar) parts.push(iconString)
    if (showTimerInBar || !showIconInBar) parts.push(timeString)
    return parts.join(" ")
  }

  // Label for vertical bar
  readonly property string verticalBarLabel: {
    var mins = Math.ceil(timeLeft / 60)
    return iconString + "\n" + mins + "m"
  }

  function durationForPhase(p) {
    if (p === Model.PHASE_SHORT_BREAK) return shortBreakMinutes * 60
    if (p === Model.PHASE_LONG_BREAK) return longBreakMinutes * 60
    return workMinutes * 60
  }

  function claimMaster() {
    isMasterTimer = true
  }

  readonly property string soundDispatcher: home + "/DOTfiles/scripts/Pomodoro_and_LockScreen_Integration/pomodoro_sound.sh"

  function playSound(action) {
    if (!soundEnabled) return
    Quickshell.execDetached([soundDispatcher, action])
  }

  // Seconds left, computed from the deadline whenever a session is running.
  function remainingSeconds() {
    if (state !== Model.STATE_RUNNING) return Math.max(0, timeLeft)
    if (endsAt > 0) return Model.secondsUntil(endsAt, Date.now())
    return Math.max(0, timeLeft)
  }

  function start() {
    claimMaster()
    if (timeLeft <= 0) {
      timeLeft = durationForPhase(phase)
      totalSeconds = timeLeft
    }
    endsAt = Date.now() + timeLeft * 1000
    state = Model.STATE_RUNNING
    graceNotified = false
    playSound("start")
    publish()
  }

  function pause() {
    claimMaster()
    timeLeft = remainingSeconds()
    endsAt = 0
    state = Model.STATE_PAUSED
    graceNotified = false
    playSound("stop")
    publish()
  }

  function togglePlayPause() {
    claimMaster()
    if (isRunning) pause()
    else start()
  }

  function reset() {
    claimMaster()
    state = Model.STATE_IDLE
    totalSeconds = durationForPhase(phase)
    timeLeft = totalSeconds
    endsAt = 0
    graceNotified = false
    playSound("stop")
    publish()
  }

  function setPhase(newPhase, autoStart) {
    claimMaster()
    phase = newPhase
    totalSeconds = durationForPhase(newPhase)
    timeLeft = totalSeconds
    endsAt = 0
    graceNotified = false
    if (autoStart) {
      endsAt = Date.now() + totalSeconds * 1000
      state = Model.STATE_RUNNING
      playSound("start")
    } else {
      state = Model.STATE_IDLE
    }
    publish()
  }

  function skipPhase() {
    claimMaster()
    var nextInfo = Model.nextPhaseInfo(phase, completedSessions, longBreakInterval)
    completedSessions = nextInfo.completedSessions
    setPhase(nextInfo.nextPhase, false)
  }

  function adjustTime(secondsDelta) {
    claimMaster()
    var base = isRunning ? remainingSeconds() : timeLeft
    var next = Model.clamp(base + secondsDelta, 5, 7200)
    timeLeft = next
    if (isRunning) endsAt = Date.now() + next * 1000
    if (next > totalSeconds) totalSeconds = next
    publish()
  }

  function finishSession() {
    var oldPhase = phase
    var nextInfo = Model.nextPhaseInfo(phase, completedSessions, longBreakInterval)
    var nextPhase = nextInfo.nextPhase
    completedSessions = nextInfo.completedSessions

    // Desktop Notification (Auto-Dismiss in 4 seconds)
    if (notifyEnabled) {
      var headline = Model.phaseNotificationHeadline(oldPhase)
      var desc = Model.phaseNotificationDescription(nextPhase)
      var glyph = Model.phaseIcon(oldPhase)
      Quickshell.execDetached([
        "omarchy-notification-send",
        "-t", "4000",
        "-g", glyph,
        "-u", "normal",
        headline,
        desc
      ])
    }

    // Audio Chime (80% capped)
    playSound("stop")

    // Auto-Lock Desktop when Focus Work ends!
    if (oldPhase === Model.PHASE_WORK) {
      Quickshell.execDetached(["omarchy", "system", "lock"])
    }

    var autoStart = (nextPhase === Model.PHASE_WORK) ? autoStartWork : autoStartBreaks
    setPhase(nextPhase, autoStart)
  }

  // Take ownership and publish the next seq. Any local user action goes through
  // here, so acting on any monitor's widget moves the countdown to that instance
  // instead of being ignored by the previous owner.
  function publish() {
    if (!isMasterTimer) isMasterTimer = true
    localSeq += 1
    broadcastState()
  }

  function broadcastState() {
    if (!isMasterTimer || syncingFromShared) return
    var remain = remainingSeconds()
    var isBreak = (phase === Model.PHASE_SHORT_BREAK || phase === Model.PHASE_LONG_BREAK)
    lastWrite = Date.now()
    lastAdopt = lastWrite
    var stateJson = JSON.stringify({
      seq: localSeq,
      masterId: instanceId,
      issuedAt: lastWrite,
      phase: phase,
      phaseTitle: Model.phaseTitle(phase),
      phaseIcon: Model.phaseIcon(phase),
      state: state,
      endsAt: (state === Model.STATE_RUNNING ? endsAt : 0),
      timeLeft: remain,
      totalSeconds: totalSeconds,
      completedSessions: completedSessions,
      longBreakInterval: longBreakInterval,
      progress: Model.calcProgress(remain, totalSeconds),
      timeString: Model.formatTime(remain),
      isBreak: isBreak,
      isRunning: isRunning,
      isPaused: isPaused,
      isIdle: isIdle
    })
    Quickshell.execDetached(["bash", "-c", "echo '" + stateJson.replace(/'/g, "'\\''") + "' > \"${XDG_RUNTIME_DIR:-/tmp}/omarchy-pomodoro-state.json\""])
  }

  function tick() {
    if (state !== Model.STATE_RUNNING) return
    var remain = remainingSeconds()
    if (remain <= 0) {
      timeLeft = 0
      if (isMasterTimer) finishSession()
      return
    }
    if (remain !== timeLeft) timeLeft = remain
    if (isMasterTimer && phase === Model.PHASE_WORK && remain <= 5 && !graceNotified) {
      graceNotified = true
      playSound("grace")
      if (notifyEnabled) {
        Quickshell.execDetached([
          "omarchy-notification-send",
          "-t", "4000",
          "-g", "☕",
          "-u", "normal",
          "Focus Session Complete in 5s",
          "Break starting in 5 seconds..."
        ])
      }
    }
  }

  function resetSessionsCount() {
    claimMaster()
    completedSessions = 0
    publish()
  }

  // --- Shared state ---------------------------------------------------------

  FileView {
    id: sharedStateFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/tmp") + "/omarchy-pomodoro-state.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.syncFromSharedState(text())
  }

  function syncFromSharedState(raw) {
    var content = String(raw || "").trim()
    if (!content) return
    try {
      var d = JSON.parse(content)
      if (!d) return
      var incomingId = String(d.masterId || "")
      var incomingSeq = Model.stateSeq(d)
      // Our own write coming back: just keep the bookkeeping straight.
      if (incomingId === root.instanceId) {
        if (incomingSeq > localSeq) localSeq = incomingSeq
        lastAdopt = Date.now()
        return
      }
      // Stale writes lose. Equal seq is decided by instanceId so both sides of a
      // simultaneous write agree on exactly one winner — no mutual yield.
      if (incomingSeq < localSeq) return
      if (incomingSeq === localSeq && incomingId > root.instanceId) return
      localSeq = incomingSeq
      isMasterTimer = false
      lastAdopt = Date.now()
      syncingFromShared = true
      if (d.phase !== undefined && phase !== d.phase) phase = d.phase
      if (d.state !== undefined && state !== d.state) state = d.state
      var incomingEnds = Number(d.endsAt) || 0
      if (incomingEnds !== endsAt) endsAt = incomingEnds
      if (state === Model.STATE_RUNNING && endsAt > 0) {
        timeLeft = Model.secondsUntil(endsAt, Date.now())
      } else if (d.timeLeft !== undefined) {
        timeLeft = d.timeLeft
      }
      if (d.totalSeconds !== undefined && totalSeconds !== d.totalSeconds) totalSeconds = d.totalSeconds
      if (d.completedSessions !== undefined && completedSessions !== d.completedSessions) completedSessions = d.completedSessions
      if (state !== Model.STATE_RUNNING) graceNotified = false
      syncingFromShared = false
    } catch (e) {
      syncingFromShared = false
    }
  }

  // No update from the owner for `takeoverAfterMs` while a session is running:
  // adopt the deadline ourselves so the countdown resumes with no user action.
  function watchdog() {
    if (state !== Model.STATE_RUNNING) return
    if (isMasterTimer) return
    if (Date.now() - lastAdopt < takeoverAfterMs) return
    claimMaster()
    timeLeft = remainingSeconds()
    publish()
  }

  // 1-second display tick. Runs on every instance (the display is derived from
  // the shared deadline), but only the owner may finish the session.
  Timer {
    id: countdownTimer
    interval: 1000
    repeat: true
    running: root.state === Model.STATE_RUNNING
    onTriggered: root.tick()
  }

  // Owner heartbeat: proves the countdown is alive to the other monitors.
  Timer {
    id: heartbeatTimer
    interval: root.heartbeatMs
    repeat: true
    running: root.isMasterTimer && root.state === Model.STATE_RUNNING
    onTriggered: root.publish()
  }

  Timer {
    id: watchdogTimer
    interval: 2000
    repeat: true
    running: true
    onTriggered: root.watchdog()
  }

  // Native auto-start on boot & crash recovery hook
  Timer {
    id: autoStartBootTimer
    interval: 500
    repeat: false
    running: true
    onTriggered: root.bootstrapFromShared()
  }

  // Bar surfaces are built when a screen appears — including one that was only
  // switched off (DPMS) or plugged in mid-session. Give the shared file time to
  // load before deciding there is no state: deciding early is what let a late
  // instance wipe a running session and start a fresh 25:00.
  property int bootAttempts: 0

  Timer {
    id: bootRetryTimer
    interval: 250
    repeat: false
    onTriggered: root.bootstrapFromShared()
  }

  function bootstrapFromShared() {
    if (syncingFromShared) return
    if (!sharedStateFile.loaded && bootAttempts < 16) {
      bootAttempts += 1
      bootRetryTimer.start()
      return
    }
    bootAttempts = 0
    var rawState = sharedStateFile.loaded ? sharedStateFile.text() : ""
    if (!String(rawState || "").trim()) {
      if (autoStartOnBoot && isIdle) start()
      return
    }
    try {
      var d = JSON.parse(rawState)
      if (!d) {
        if (autoStartOnBoot && isIdle) start()
        return
      }
      var incomingSeq = Model.stateSeq(d)
      var incomingEnds = Number(d.endsAt) || 0
      if (d.state === Model.STATE_RUNNING && incomingEnds > Date.now() + 1000) {
        // Resume the exact in-flight session, deadline included.
        claimMaster()
        if (incomingSeq > localSeq) localSeq = incomingSeq
        phase = d.phase || Model.PHASE_WORK
        endsAt = incomingEnds
        totalSeconds = d.totalSeconds || durationForPhase(phase)
        completedSessions = d.completedSessions || 0
        timeLeft = Model.secondsUntil(endsAt, Date.now())
        graceNotified = false
        state = Model.STATE_RUNNING
        publish()
        return
      }
      if (d.state === Model.STATE_RUNNING) {
        // A session whose deadline passed while no shell instance was running.
        // Do not chime or lock the screen for a session that ended while the
        // machine was off; land on the next phase, idle, with a full duration.
        claimMaster()
        if (incomingSeq > localSeq) localSeq = incomingSeq
        var nextInfo = Model.nextPhaseInfo(d.phase || Model.PHASE_WORK,
                                           d.completedSessions || 0,
                                           d.longBreakInterval || longBreakInterval)
        completedSessions = nextInfo.completedSessions
        setPhase(nextInfo.nextPhase, false)
        return
      }
      if (d.state === Model.STATE_PAUSED && d.timeLeft > 0) {
        claimMaster()
        if (incomingSeq > localSeq) localSeq = incomingSeq
        phase = d.phase || Model.PHASE_WORK
        timeLeft = d.timeLeft
        totalSeconds = d.totalSeconds || durationForPhase(phase)
        completedSessions = d.completedSessions || 0
        endsAt = 0
        graceNotified = false
        state = Model.STATE_PAUSED
        publish()
        return
      }
      if (autoStartOnBoot && isIdle) start()
    } catch (e) {
      if (autoStartOnBoot && isIdle) start()
    }
  }

  // Contract for shell.summon / hide / toggle and Bar panel routing
  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false

  function open() {
    if (panelLoader.item) panelLoader.item.open()
  }

  function close() {
    if (panelLoader.item) panelLoader.item.close()
  }

  function togglePanel() {
    if (panelLoader.item) panelLoader.item.toggle()
  }

  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

  function closeForPopoutSwitch() {
    if (panelLoader.item) panelLoader.item.closeForPopoutSwitch()
  }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onBarChanged: injectPanel()
  onSettingsChanged: {
    injectPanel()
    if (isIdle) {
      totalSeconds = durationForPhase(phase)
      timeLeft = totalSeconds
    }
  }

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  IpcHandler {
    target: "omarchy-pomodoro"

    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function start(): void { root.start() }
    function pause(): void { root.pause() }
    function toggleRunning(): void { root.togglePlayPause() }
    function reset(): void { root.reset() }
    function skip(): void { root.skipPhase() }
    function setWork(): void { root.setPhase(Model.PHASE_WORK, false) }
    function setShortBreak(): void { root.setPhase(Model.PHASE_SHORT_BREAK, false) }
    function setLongBreak(): void { root.setPhase(Model.PHASE_LONG_BREAK, false) }
    function addMinute(): void { root.adjustTime(60) }
    function subMinute(): void { root.adjustTime(-60) }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.vertical ? root.verticalBarLabel : root.barLabel
    hasVisualContent: true
    active: root.isIdle || root.isPaused
    activeColor: root.isIdle ? "#f7768e" : (root.isPaused ? "#e0af68" : "#7aa2f7")
    foreground: root.isIdle ? "#f7768e" : (root.isPaused ? "#e0af68" : (root.isRunning ? (root.isBreak ? (root.phase === Model.PHASE_LONG_BREAK ? "#bb9af7" : "#73daca") : "#7aa2f7") : (root.bar ? root.bar.barForeground : Color.foreground)))
    dimmed: false
    horizontalMargin: 8.5
    verticalPadding: 6
    tooltipText: ""

    onPressed: function(b) {
      if (b === Qt.RightButton) {
        root.togglePlayPause()
      } else if (b === Qt.MiddleButton) {
        root.skipPhase()
      } else {
        root.togglePanel()
      }
    }

    onWheelMoved: function(delta) {
      if (delta > 0) root.adjustTime(60)
      else if (delta < 0) root.adjustTime(-60)
    }
  }
}
