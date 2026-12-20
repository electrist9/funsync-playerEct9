/**
 * @vitest-environment node
 * No DOM required — skips jsdom construction. See notes/CLAUDE.md
 * "Test environments" before changing this or adding DOM here.
 */
// Per-device Edge Hold (Z key) participation.
//
// User report 2026-12: pressing Z stops EVERY device; the user wants to
// choose WHICH devices the hold silences. The mask lives in
// buttplug-sync.js: `_edgeHoldMap` (deviceIndex → false for opted-out
// devices; absent entry = participates, i.e. today's behavior) plus the
// transient `_edgeMuted` set filled by `beginEdgeMute()` when a hold
// arms. Every funscript send path skips muted devices — a send-skip
// like `_featureOn`, NOT a reset — while the sync engine keeps running
// so opted-out devices keep following the script. app.js _onEdgeHold
// only stops the engine itself when the whole fleet participates.
import { describe, it, expect, vi } from 'vitest';
import { ButtplugSync } from '../../renderer/js/buttplug-sync.js';

function device(overrides = {}) {
  return {
    index: 0,
    name: 'Test Device',
    canLinear: false,
    canVibrate: false,
    canRotate: false,
    canScalar: false,
    canOscillate: false,
    ...overrides,
  };
}

function makeSync(devices) {
  const buttplug = {
    connected: true,
    devices,
    sendLinear: vi.fn(),
    sendVibrate: vi.fn(),
    sendRotate: vi.fn(),
    sendScalar: vi.fn(),
    sendOscillate: vi.fn(),
    stopAll: vi.fn().mockResolvedValue(undefined),
  };
  const sync = new ButtplugSync({
    buttplugManager: buttplug,
    videoPlayer: { video: { addEventListener: vi.fn(), removeEventListener: vi.fn() }, currentTime: 0, paused: true },
    funscriptEngine: { isLoaded: true, getActions: () => [] },
  });
  return { sync, buttplug };
}

/** Drive one dispatch tick directly, bypassing the scheduler. */
function tick(sync, { pos, prevPos, durationMs = 100 }) {
  sync._sendToDevices(pos, durationMs, prevPos, { sinceLastMs: durationMs });
}

describe('edge hold participation — defaults', () => {
  it('defaults to participating (Z stops the device)', () => {
    const { sync } = makeSync([device({ canVibrate: true })]);
    expect(sync.getEdgeHoldParticipation(0)).toBe(true);
  });

  it('opt-out round-trips; opting back in restores the default entry', () => {
    const { sync } = makeSync([device({ canVibrate: true })]);
    sync.setEdgeHoldParticipation(0, false);
    expect(sync.getEdgeHoldParticipation(0)).toBe(false);
    sync.setEdgeHoldParticipation(0, true);
    expect(sync.getEdgeHoldParticipation(0)).toBe(true);
    // Only opt-outs are stored (features-map rule: absent = default).
    expect(sync._edgeHoldMap.has(0)).toBe(false);
  });
});

describe('edge hold — muted devices skip sends, opted-out keep running', () => {
  it('beginEdgeMute mutes only participating devices', () => {
    const devices = [
      device({ index: 0, name: 'A', canVibrate: true }),
      device({ index: 1, name: 'B', canVibrate: true }),
    ];
    const { sync } = makeSync(devices);
    sync.setEdgeHoldParticipation(1, false);

    const muted = sync.beginEdgeMute();
    expect(muted).toEqual([0]);
    expect(sync.isEdgeMuted(0)).toBe(true);
    expect(sync.isEdgeMuted(1)).toBe(false);
  });

  it('all participants by default → every device muted', () => {
    const devices = [
      device({ index: 0, name: 'A', canVibrate: true }),
      device({ index: 1, name: 'B', canVibrate: true }),
    ];
    const { sync } = makeSync(devices);
    expect(sync.beginEdgeMute().sort()).toEqual([0, 1]);
  });

  it('vibrate sends skip muted devices; opted-out device keeps following', () => {
    const devices = [
      device({ index: 0, name: 'A', canVibrate: true }),
      device({ index: 1, name: 'B', canVibrate: true }),
    ];
    const { sync, buttplug } = makeSync(devices);
    sync.setEdgeHoldParticipation(1, false);
    sync.beginEdgeMute();

    tick(sync, { pos: 80, prevPos: 20 });
    tick(sync, { pos: 30, prevPos: 80 });
    const vibTargets = buttplug.sendVibrate.mock.calls.map((c) => c[0]);
    expect(vibTargets).toContain(1);
    expect(vibTargets).not.toContain(0);
  });

  it('linear sends skip muted devices; opted-out device keeps following', () => {
    const devices = [
      device({ index: 0, name: 'A', canLinear: true }),
      device({ index: 1, name: 'B', canLinear: true }),
    ];
    const { sync, buttplug } = makeSync(devices);
    sync.setEdgeHoldParticipation(1, false);
    sync.beginEdgeMute();

    tick(sync, { pos: 80, prevPos: 20 });
    tick(sync, { pos: 30, prevPos: 80 });
    const linTargets = buttplug.sendLinear.mock.calls.map((c) => c[0]);
    expect(linTargets).toContain(1);
    expect(linTargets).not.toContain(0);
  });

  it('clearEdgeMute resumes every device on the next send', () => {
    const devices = [
      device({ index: 0, name: 'A', canVibrate: true }),
      device({ index: 1, name: 'B', canVibrate: true }),
    ];
    const { sync, buttplug } = makeSync(devices);
    sync.setEdgeHoldParticipation(1, false);
    sync.beginEdgeMute();
    tick(sync, { pos: 80, prevPos: 20 });
    sync.clearEdgeMute();

    // Big jump after the hold so the dirty check passes for both devices.
    tick(sync, { pos: 20, prevPos: 80 });
    const vibTargets = buttplug.sendVibrate.mock.calls.map((c) => c[0]);
    expect(vibTargets).toContain(0);
    expect(vibTargets).toContain(1);
  });

  it('beginEdgeMute twice replaces the mask (no stale mutes)', () => {
    const devices = [
      device({ index: 0, name: 'A', canVibrate: true }),
      device({ index: 1, name: 'B', canVibrate: true }),
    ];
    const { sync } = makeSync(devices);
    sync.beginEdgeMute();               // both muted
    sync.setEdgeHoldParticipation(1, false);
    expect(sync.beginEdgeMute()).toEqual([0]);
    expect(sync.isEdgeMuted(1)).toBe(false);
  });
});

describe('edge hold — clearDeviceState drops participation and mutes', () => {
  it('a recycled index inherits neither the opt-out nor a live mute', () => {
    const devices = [device({ index: 0, name: 'A', canVibrate: true })];
    const { sync } = makeSync(devices);
    sync.setEdgeHoldParticipation(0, false);
    sync.beginEdgeMute(); // nothing muted here (device opted out)
    sync.setEdgeHoldParticipation(0, true);
    sync.beginEdgeMute(); // now index 0 is muted

    sync.clearDeviceState(0);
    expect(sync.getEdgeHoldParticipation(0)).toBe(true);
    expect(sync.isEdgeMuted(0)).toBe(false);
  });
});
