/**
 * Unit tests for the VR screen's life-size floor-fold
 * (backend/vr-remote/js/vr-screen.js). The vendored three.module.js is a pure
 * JS module and VRScreen needs no WebGL context, so these tests assert the
 * quad/strip transforms and the canvas-texture UV remaps directly.
 * Fold semantics (ported from fullscalevrphotogallery web/src/xrGallery.ts,
 * MIT): the quad keeps only the canvas rows above the soles (uv v window
 * [vSole, 1]); a horizontal strip on the floor samples rows [vBot, vSole]
 * across the photo's u window [uL, uR].
 */
import { describe, it, expect } from 'vitest';
import * as THREE from '../../backend/vr-remote/vendor/three/three.module.js';
import { VRScreen } from '../../backend/vr-remote/js/vr-screen.js';

function makeScreen() {
  const parent = new THREE.Group();
  const texture = { isTexture: true, version: 1 };
  const screen = new VRScreen(texture, parent);
  return { screen, parent, texture };
}

function uvPairs(geometry) {
  const uv = geometry.attributes.uv;
  const out = [];
  for (let i = 0; i < uv.count; i += 1) {
    out.push([uv.getX(i), uv.getY(i)]);
  }
  return out;
}

function defaultUv(geometry) {
  const uv = geometry.attributes.uv;
  const vs = [];
  const us = [];
  for (let i = 0; i < uv.count; i += 1) {
    us.push(uv.getX(i));
    vs.push(uv.getY(i));
  }
  return { us, vs };
}

const FOLD_A = { h: 0.3, w: 1.4, vSole: 0.8, vBot: 0.55, uL: 0.1, uR: 0.9 };
const FOLD_B = { h: 0.45, w: 1.2, vSole: 0.7, vBot: 0.4, uL: 0.25, uR: 0.75 };

describe('VRScreen life-size plane', () => {
  it('scales and centres the quad at the requested physical size', () => {
    const { screen } = makeScreen();
    screen.setLifeSizePlane(1.7, 2.1, 1.05, null);
    expect(screen.quad.scale.x).toBeCloseTo(1.7 / 3.2, 6);
    expect(screen.quad.scale.y).toBeCloseTo(2.1 / 1.8, 6);
    expect(screen.quad.position.x).toBe(0);
    expect(screen.quad.position.y).toBe(1.05);
    expect(screen.quad.position.z).toBe(-2.6);
  });

  it('rejects non-positive sizes and keeps the normal layout', () => {
    const { screen } = makeScreen();
    screen.setLifeSizePlane(0, 2, 1, null);
    screen.setLifeSizePlane(2, -1, 1, null);
    screen.setLifeSizePlane(2, 2, Number.NaN, null);
    expect(screen._life).toBeNull();
    expect(screen.quad.scale.x).toBe(1);
    expect(screen.quad.position.y).toBeCloseTo(0.75 + 0.9, 6);
  });

  it('clearLifeSizePlane restores the fitted layout', () => {
    const { screen } = makeScreen();
    screen.setLifeSizePlane(1.7, 2.1, 1.05, FOLD_A);
    screen.clearLifeSizePlane();
    expect(screen._life).toBeNull();
    expect(screen.quad.scale.x).toBe(1);
    expect(screen.quad.position.y).toBeCloseTo(1.65, 6);
    if (screen._foldStrip) expect(screen._foldStrip.visible).toBe(false);
  });
});

describe('VRScreen floor-fold', () => {
  it('quad keeps the full-width canvas window above the sole line', () => {
    const { screen } = makeScreen();
    const before = defaultUv(screen.quad.geometry);
    // PlaneGeometry default: top vertices v=1, bottom vertices v=0.
    expect([...before.vs].sort()).toEqual([0, 0, 1, 1]);
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    const after = uvPairs(screen.quad.geometry);
    expect(after).toHaveLength(4);
    for (const [u, v] of after) {
      expect(u).toBeCloseTo(u < 0.5 ? 0 : 1, 6); // full canvas width
      const expectV = v > 0.9 ? 1 : FOLD_A.vSole;
      expect(v).toBeCloseTo(expectV, 6);
    }
  });

  it('creates a floor strip with the fold geometry and uv window', () => {
    const { screen, parent, texture } = makeScreen();
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    const strip = screen._foldStrip;
    expect(strip).toBeTruthy();
    expect(strip.visible).toBe(true);
    expect(parent.children).toContain(strip);
    expect(strip.material.map).toBe(texture);
    expect(strip.rotation.x).toBeCloseTo(-Math.PI / 2, 6);
    expect(strip.scale.x).toBeCloseTo(FOLD_A.w, 6);
    expect(strip.scale.y).toBeCloseTo(FOLD_A.h, 6);
    expect(strip.position.x).toBe(0);
    expect(strip.position.y).toBeCloseTo(0.002, 6);
    expect(strip.position.z).toBeCloseTo(-2.6 + FOLD_A.h / 2, 6);
    // uv semantics, per vertex: u maps [0,1]→[uL,uR], v maps [0,1]→[vBot,vSole].
    const uv = strip.geometry.attributes.uv;
    const sd = screen._stripUvDefault;
    expect(sd).toBeTruthy();
    for (let i = 0; i < uv.count; i += 1) {
      const u = FOLD_A.uL + (FOLD_A.uR - FOLD_A.uL) * sd[i * 2];
      const v = FOLD_A.vBot + (FOLD_A.vSole - FOLD_A.vBot) * sd[i * 2 + 1];
      expect(uv.getX(i)).toBeCloseTo(u, 6);
      expect(uv.getY(i)).toBeCloseTo(v, 6);
    }
    // The fold line (plane +y, world −z end) samples the sole line exactly.
    const pairByV = uvPairs(strip.geometry);
    const vs = pairByV.map((p) => p[1]);
    expect(Math.max(...vs)).toBeCloseTo(FOLD_A.vSole, 6);
    expect(Math.min(...vs)).toBeCloseTo(FOLD_A.vBot, 6);
  });

  it('successive folds do not compound (remaps read pristine defaults)', () => {
    const { screen } = makeScreen();
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_B);
    const uv = screen.quad.geometry.attributes.uv;
    for (let i = 0; i < uv.count; i += 1) {
      const v = uv.getY(i);
      expect(v).toBeCloseTo(v > 0.9 ? 1 : FOLD_B.vSole, 6);
    }
    const s = screen._foldStrip.geometry.attributes.uv;
    const sd = screen._stripUvDefault;
    for (let i = 0; i < s.count; i += 1) {
      const u = FOLD_B.uL + (FOLD_B.uR - FOLD_B.uL) * sd[i * 2];
      const v = FOLD_B.vBot + (FOLD_B.vSole - FOLD_B.vBot) * sd[i * 2 + 1];
      expect(s.getX(i)).toBeCloseTo(u, 6);
      expect(s.getY(i)).toBeCloseTo(v, 6);
    }
  });

  it('clearing the fold restores the quad uv and hides the strip', () => {
    const { screen } = makeScreen();
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    const captured = [...screen._foldUvDefault];
    screen.clearLifeSizePlane();
    expect(screen._foldStrip.visible).toBe(false);
    const uv = screen.quad.geometry.attributes.uv;
    for (let i = 0; i < uv.count; i += 1) {
      expect(uv.getY(i)).toBeCloseTo(captured[i], 6);
    }
  });

  it('invalid fold shapes leave the quad unremapped and the strip hidden', () => {
    const { screen } = makeScreen();
    const before = defaultUv(screen.quad.geometry);
    screen.setLifeSizePlane(1.7, 1.4, 0.7, { h: 0, w: 1, vSole: 0.8, vBot: 0.5, uL: 0, uR: 1 });
    expect(screen._life.fold).toBeNull();
    if (screen._foldStrip) expect(screen._foldStrip.visible).toBe(false);
    const after = defaultUv(screen.quad.geometry);
    for (let i = 0; i < after.vs.length; i += 1) {
      expect(after.vs[i]).toBeCloseTo(before.vs[i], 6);
    }
  });

  it('setTexture re-points the strip material at the new texture', () => {
    const { screen } = makeScreen();
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    const tex2 = { isTexture: true, version: 2 };
    screen.setTexture(tex2);
    expect(screen.quad.material.map).toBe(tex2);
    expect(screen._foldStrip.material.map).toBe(tex2);
  });

  it('a lazily created strip samples the current texture, not the video one', () => {
    // The strip is created at the first floor-fold, typically long after
    // the slideshow swapped in its canvas texture — it must not fall back
    // to the constructor's video texture.
    const { screen, texture } = makeScreen();
    const tex2 = { isTexture: true, version: 2 };
    screen.setTexture(tex2);
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    expect(screen._foldStrip.material.map).toBe(tex2);
    expect(screen._foldStrip.material.map).not.toBe(texture);
  });

  it('dispose removes the strip from the parent', () => {
    const { screen, parent } = makeScreen();
    screen.setLifeSizePlane(1.7, 1.4, 0.7, FOLD_A);
    const strip = screen._foldStrip;
    screen.dispose();
    expect(screen._foldStrip).toBeNull();
    expect(parent.children).not.toContain(strip);
  });
});
