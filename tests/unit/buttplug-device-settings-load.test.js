/**
 * @vitest-environment node
 * Source-consistency + logic-mirror checks — no DOM. See notes/CLAUDE.md "Test environments".
 */
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

// Regression for the 2026-12 user report: per-device buttplug settings
// (safety cap, source modes, feature toggles, Edge Hold) were NOT applied
// at startup. Device = two "JoyHub Vortex Tongue" cards. Two independent
// bugs, both pinned here:
//  A. `_loadButtplugDeviceSettings` looked up saved settings with the
//     EXACT `${index}:${name}` key. Intiface numbers devices per scan
//     session, so "0:JoyHub Vortex Tongue" / "6:JoyHub Vortex Tongue"
//     came back as devices 0 and 1 next start — the second card matched
//     nothing and kept engine defaults (screenshot: card 2 showed 70%
//     cap and default sources while the save said 100%).
//  B. The post-load UI refresh block only re-synced invert, the FIRST
//     mode select (vibe), feature checkboxes and chips. Rows are built
//     from the engine before load runs, so rotate/scalar/oscillate
//     selects, the Edge Hold / ramp-up checkboxes, the safety cap
//     slider + readout and the range/cutoff sliders kept showing stale
//     defaults even after the engine values were applied.
// The panel itself is not constructible under jsdom, so — following
// buttplug-feature-transform-persistence.test.js and edge-hold-wiring
// .test.js — layer 1 mirrors the matching logic and layer 2 asserts the
// source keeps the wiring the mirror describes.

const read = (p) => fs.readFileSync(path.resolve(process.cwd(), p), 'utf8');
const PANEL = read('renderer/components/connection-panel.js');

/**
 * Mirrors `connection-panel.js::_matchSavedSettings`. Any change there
 * has to keep these invariants true.
 */
function matchSavedSettings(perDevice, devices) {
  const byName = new Map();
  for (const [key, val] of Object.entries(perDevice)) {
    let name = key;
    let savedIndex = null;
    const colon = key.indexOf(':');
    if (colon > 0 && /^\d+$/.test(key.slice(0, colon))) {
      savedIndex = parseInt(key.slice(0, colon), 10);
      name = key.slice(colon + 1);
    }
    if (!byName.has(name)) byName.set(name, []);
    byName.get(name).push({ savedIndex, val, used: false });
  }
  const assigned = new Map();
  for (const dev of devices) {
    const hit = (byName.get(dev.name) || []).find((e) => e.savedIndex === dev.index && !e.used);
    if (hit) {
      hit.used = true;
      assigned.set(dev.index, hit.val);
    }
  }
  for (const dev of devices) {
    if (assigned.has(dev.index)) continue;
    const rest = (byName.get(dev.name) || [])
      .filter((e) => !e.used)
      .sort((a, b) => (a.savedIndex ?? -1) - (b.savedIndex ?? -1));
    if (rest.length > 0) {
      rest[0].used = true;
      assigned.set(dev.index, rest[0].val);
    }
  }
  return assigned;
}

describe('saved per-device settings survive device renumbering (2026-12 report)', () => {
  const dev = (index, name) => ({ index, name });

  it('applies BOTH tongues when only one saved index still matches', () => {
    // The exact user save: "0:…" and "6:…", back next session as 0 and 1.
    const saved = {
      '0:JoyHub Vortex Tongue': { maxIntensity: 100, tag: 'card1' },
      '6:JoyHub Vortex Tongue': { maxIntensity: 100, tag: 'card2' },
    };
    const assigned = matchSavedSettings(saved, [
      dev(0, 'JoyHub Vortex Tongue'),
      dev(1, 'JoyHub Vortex Tongue'),
    ]);
    expect(assigned.get(0).tag).toBe('card1');
    // Was UNMATCHED before the fix → card 2 kept every default.
    expect(assigned.get(1).tag).toBe('card2');
  });

  it('pairs duplicate names by saved-index order when every index moved', () => {
    const saved = {
      '2:Tongue': { tag: 'first' },
      '7:Tongue': { tag: 'second' },
    };
    const assigned = matchSavedSettings(saved, [dev(0, 'Tongue'), dev(1, 'Tongue')]);
    expect(assigned.get(0).tag).toBe('first');
    expect(assigned.get(1).tag).toBe('second');
  });

  it('exact index match claims its entry before positional pairing', () => {
    const saved = {
      '0:Tongue': { tag: 'zero' },
      '3:Tongue': { tag: 'three' },
    };
    // Device order reversed on purpose: pairing must not steal "0:…".
    const assigned = matchSavedSettings(saved, [dev(1, 'Tongue'), dev(0, 'Tongue')]);
    expect(assigned.get(0).tag).toBe('zero');
    expect(assigned.get(1).tag).toBe('three');
  });

  it('legacy name-only keys still load (backwards compat)', () => {
    const saved = { 'The Handy': { axisAssignment: 'L1' } };
    const assigned = matchSavedSettings(saved, [dev(3, 'The Handy')]);
    expect(assigned.get(3).axisAssignment).toBe('L1');
  });

  it('names containing colons split on the FIRST colon only', () => {
    const saved = { '9:Foo: Bar': { tag: 'x' } };
    const assigned = matchSavedSettings(saved, [dev(2, 'Foo: Bar')]);
    expect(assigned.get(2).tag).toBe('x');
  });

  it('unmatched devices get nothing (no cross-name bleed)', () => {
    const saved = { '4:B': { tag: 'b' } };
    const assigned = matchSavedSettings(saved, [dev(0, 'A'), dev(1, 'B')]);
    expect(assigned.has(0)).toBe(false);
    expect(assigned.get(1).tag).toBe('b');
  });

  it('fewer saved entries than devices: only some get assigned', () => {
    const saved = { '5:Tongue': { tag: 'only' } };
    const assigned = matchSavedSettings(saved, [dev(0, 'Tongue'), dev(1, 'Tongue')]);
    expect(assigned.get(0).tag).toBe('only');
    expect(assigned.has(1)).toBe(false);
  });
});

describe('connection-panel load/refresh wiring (source pins)', () => {
  it('load resolves saved entries via _matchSavedSettings, not the raw index key', () => {
    expect(PANEL).toContain('_matchSavedSettings(perDevice, devices)');
    expect(PANEL).toContain('const saved = assigned.get(dev.index);');
    // The old exact-key lookup (with its name-only fallback) is gone.
    expect(PANEL).not.toContain('|| perDevice[dev.name]');
  });

  it('the post-load UI refresh covers every control the loader can change', () => {
    const refresh = PANEL.slice(
      PANEL.indexOf('// Update UI controls to match loaded settings'),
      PANEL.indexOf('_showVibeModeHelp(anchorEl)'),
    );
    expect(refresh.length, 'refresh block found').toBeGreaterThan(0);
    // All mode selects — not just the first (vibe) one.
    expect(refresh).toContain('data-mode-type');
    expect(refresh).toContain('getScalarMode');
    expect(refresh).toContain('getRotateMode');
    expect(refresh).toContain('getOscillateMode');
    // Edge Hold checkbox reflects the applied participation flag.
    expect(refresh).toContain('data-edge-hold-toggle');
    expect(refresh).toContain('getEdgeHoldParticipation');
    // Safety cap slider + readout (incl. warn styling threshold).
    expect(refresh).toContain('data-cap-slider');
    expect(refresh).toContain('getMaxIntensity');
    expect(refresh).toContain('connection-panel__safety-value--warn');
    // Ramp-up checkbox.
    expect(refresh).toContain('data-ramp-toggle');
    expect(refresh).toContain('getRampUp');
    // Range / cutoff dual sliders + readouts.
    expect(refresh).toContain('data-range-min');
    expect(refresh).toContain('getDeviceRange');
    expect(refresh).toContain('data-cutoff-min');
    expect(refresh).toContain('getDeviceCutoff');
    // Existing coverage must survive the rewrite.
    expect(refresh).toContain('isInverted');
    expect(refresh).toContain('getVibeMode');
    expect(refresh).toContain('data-feature');
    expect(refresh).toContain('_updateFeatureChip');
  });

  it('every mode select type built by the panel has a matching refresh case', () => {
    // Regression (2026-12 report #3): the vibe select is built with type
    // 'vibe' but the refresh switch only handled 'vibrate', so a saved
    // vibration mode (e.g. JoyHub Vortex Tongue "position") never showed
    // up after a device re-scan — both Tongue cards kept the default
    // "speed" even though the engine had the saved mode applied.
    const buildTypes = [...PANEL.matchAll(/_makeModeSelect\(dev, '(\w+)'/g)].map((m) => m[1]);
    expect(new Set(buildTypes), 'vibe/rotate/oscillate/scalar built').toEqual(
      new Set(['vibe', 'rotate', 'oscillate', 'scalar']),
    );
    const refresh = PANEL.slice(
      PANEL.indexOf('// Update UI controls to match loaded settings'),
      PANEL.indexOf('_showVibeModeHelp(anchorEl)'),
    );
    for (const type of buildTypes) {
      const getter = `get${type[0].toUpperCase()}${type.slice(1)}Mode`;
      const caseRe = new RegExp(`case '${type}':[^\\n]*${getter}\\(dev\\.index\\)`);
      expect(refresh, `refresh case for '${type}' uses ${getter}()`).toMatch(caseRe);
    }
  });

  it('the controls carry the data attributes the refresh queries rely on', () => {
    for (const attr of [
      'dataset.modeType',
      'dataset.edgeHoldToggle',
      'dataset.rampToggle',
      'dataset.capSlider',
      'dataset.capValue',
      'dataset.rangeMin',
      'dataset.rangeMax',
      'dataset.rangeReadout',
      'dataset.cutoffMin',
      'dataset.cutoffMax',
      'dataset.cutoffReadout',
    ]) {
      expect(PANEL, `connection-panel.js ${attr}`).toContain(attr);
    }
  });
});
