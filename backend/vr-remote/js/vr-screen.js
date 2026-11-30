/**
 * VRScreen — owns the two ways a video can be shown in the headset:
 *
 *   flat   : the existing 16:9 screen quad (MeshBasicMaterial, VideoTexture)
 *   spatial: a BackSide sphere anchored in WORLD space, sampled through the
 *            equirect / angular-fisheye shaders with per-eye SBS/TB halves
 *
 * The sphere is parented to the (world-fixed) playback group — NOT to the
 * camera — so its orientation never follows the head: turning to look left
 * reveals the left part of the video, exactly like standing inside the
 * scene. Its position is re-centred on the viewer every frame via
 * `recenter()` (kills parallax without reintroducing head-drag). The
 * video's "front" is aligned with the viewer's heading when a mode is
 * applied, so playback always starts facing the action. Per-eye half
 * selection rides on `onBeforeRender`: while rendering an immersive frame
 * three iterates `renderer.xr.getCamera().cameras` and calls the hook with
 * each sub-camera, which we compare by identity.
 *
 * Three.js is imported here (not in vr-shaders.js), keeping shader strings
 * Node-importable.
 */

import * as THREE from '../vendor/three/three.module.js';
import { SPHERE_VERT, EQUIRECT_FRAG, FISHEYE_FRAG } from './vr-shaders.js';

const STEREO_CODE = { mono: 0, sbs: 1, tb: 2 };

// The flat quad's bottom edge is pinned this high so a thumbstick-enlarged
// screen grows upward and never covers the control panel below it.
const SCREEN_BOTTOM_Y = 0.75;

export class VRScreen {
  /**
   * @param {THREE.Texture} texture the VideoTexture / CanvasTexture to show
   * @param {THREE.Object3D} parent world-fixed group the surround sphere is
   *   attached to (identity transform — the playback rig's group)
   */
  constructor(texture, parent) {
    this.texture = texture;
    this.parent = parent;

    this.quad = new THREE.Mesh(
      new THREE.PlaneGeometry(3.2, 1.8),
      new THREE.MeshBasicMaterial({ map: texture, toneMapped: false }),
    );
    this.quad.position.set(0, 1.65, -2.6);

    // Flat-screen placement state (aspect scale × thumbstick placement; see
    // setAspect / setPlacement). Defaults reproduce the constructor layout.
    this._ax = 1;
    this._ay = 1;
    this._dist = 2.6;
    this._scale = 1;

    this.sphere = null;
    this.mode = { projection: 'flat', stereo: 'mono', fovDeg: 0 };
    this._tmp = new THREE.Vector3();

    // Life-size override (VR slideshow): when set, the quad shows the
    // slideshow canvas at a true-physical size (w × h metres) centred at
    // (0, centerY, -_dist) — bypassing both the aspect-fit scaling and the
    // bottom-edge pin. Null restores the normal layout. `fold` (floor-fold,
    // ported from fullscalevrphotogallery web/src/xrGallery.ts, MIT) bends
    // the canvas strip below the detected feet forward onto the floor as a
    // separate horizontal mesh sampling the same texture.
    this._life = null;
    this._foldStrip = null;
    this._foldUvDefault = null;
    this._stripUvDefault = null;
  }

  /** Set the shared source texture (video frame or slideshow canvas). */
  setTexture(texture) {
    this.texture = texture;
    this.quad.material.map = texture;
    this.quad.material.needsUpdate = true;
    if (this._foldStrip) {
      this._foldStrip.material.map = texture;
      this._foldStrip.material.needsUpdate = true;
    }
    if (this.sphere) {
      this.sphere.material.uniforms.tDiffuse.value = texture;
    }
  }

  /**
   * Fit the flat quad to a source's aspect ratio (only matters in flat
   * mode; the surround sphere always wraps the full frame). The quad is
   * built 3.2 × 1.8 m (16:9), so a source of any other ratio would be
   * stretched — scale it down one axis instead, keeping the bottom edge
   * pinned (see _applyQuad). Called from the video's loadedmetadata event
   * and when the slideshow swaps in its 16:9 canvas.
   */
  setAspect(width, height) {
    const w = Number(width);
    const h = Number(height);
    if (!(w > 0) || !(h > 0)) return;
    const MAX_W = 3.2;
    const MAX_H = 1.8;
    const a = w / h;
    let sw = MAX_W;
    let sh = MAX_W / a;
    if (sh > MAX_H) {
      sh = MAX_H;
      sw = MAX_H * a;
    }
    this._ax = sw / MAX_W;
    this._ay = sh / MAX_H;
    this._applyQuad();
  }

  /**
   * Thumbstick-driven placement for the flat screen: viewing distance in
   * metres and a size multiplier (both already clamped by the caller).
   * The quad's bottom edge stays pinned at SCREEN_BOTTOM_Y, so enlarging
   * the picture grows it upward, clear of the control panel underneath.
   */
  setPlacement(dist, scale) {
    this._dist = dist;
    this._scale = scale;
    this._applyQuad();
  }

  /**
   * Life-size override: place the quad at an absolute physical size
   * (w × h metres) centred at world Y = centerY, at the current viewing
   * distance. The aspect-fit scaling and bottom-pin are suspended until
   * clearLifeSizePlane(). Called per frame by the slideshow tick while
   * the life-size feature is active. Optional `fold` =
   * { h, w, vSole, vBot, uL, uR }: the strip below the detected soles
   * (metres h × w, canvas-UV window) laid onto the floor, while the quad
   * itself only shows the canvas rows above the soles.
   */
  setLifeSizePlane(w, h, centerY, fold) {
    if (!(w > 0) || !(h > 0) || !Number.isFinite(centerY)) return;
    this._life = { w, h, centerY, fold: fold && fold.h > 0 && fold.w > 0 ? fold : null };
    this._applyQuad();
  }

  clearLifeSizePlane() {
    if (!this._life) return;
    this._life = null;
    this._applyQuad();
  }

  /**
   * The normal (non-life-size) flat-quad layout in metres: what the quad
   * looks like right now if the life-size override is cleared. The
   * slideshow uses it to blend a life-size photo in/out of the fitted
   * picture when only one side of a transition has face data.
   */
  fitLayout() {
    const w = 3.2 * this._ax * this._scale;
    const h = 1.8 * this._ay * this._scale;
    return { w, h, centerY: SCREEN_BOTTOM_Y + h / 2 };
  }

  _applyQuad() {
    if (this._life) {
      const life = this._life;
      this.quad.scale.set(life.w / 3.2, life.h / 1.8, 1);
      this.quad.position.set(0, life.centerY, -this._dist);
      this._applyFold(life.fold);
      return;
    }
    this._applyFold(null);
    const halfH = 0.9 * this._ay * this._scale; // visual half-height (m)
    this.quad.scale.set(this._ax * this._scale, this._ay * this._scale, 1);
    this.quad.position.set(0, SCREEN_BOTTOM_Y + halfH, -this._dist);
  }

  /**
   * Floor-fold (床折り曲げ), ported from fullscalevrphotogallery
   * web/src/xrGallery.ts (MIT): for floor-anchored life-size photos the
   * canvas strip below the soles is UV-cut from the quad and painted onto
   * a horizontal strip lying on the floor, extending from the quad's
   * bottom edge (world Y≈0, z=-_dist) toward the viewer — the person's
   * feet touch the floor while the photo's below-feet margin keeps its
   * true size. `fold` is null whenever the fold must be off.
   */
  _applyFold(fold) {
    if (!fold || !this.quad.visible) {
      if (this._foldStrip) this._foldStrip.visible = false;
      this._resetQuadUv();
      return;
    }
    // Main quad: show only the canvas rows above the soles. THREE uv.y
    // runs 0 (plane bottom = canvas bottom row) → 1 (canvas top); remap
    // [0,1] onto [vSole, 1] so the plane's bottom edge samples the sole
    // line exactly.
    const uvAttr = this.quad.geometry.attributes.uv;
    const vSole = fold.vSole;
    for (let i = 0; i < uvAttr.count; i += 1) {
      uvAttr.setY(i, vSole + (1 - vSole) * this._foldUvAt(i));
    }
    uvAttr.needsUpdate = true;
    // Floor strip: same texture, folded forward from the quad's base.
    // With rotation.x = -90° the plane's local +y points away from the
    // viewer (z = -_dist, the fold line at the sole) and local −y toward
    // the viewer (the photo's bottom edge): v runs vSole at +y down to
    // vBot at −y. 2 mm above the floor avoids z-fighting (FSVG parity).
    this._applyStrip();
    const strip = this._foldStrip;
    strip.scale.set(fold.w, fold.h, 1);
    strip.position.set(0, 0.002, -this._dist + fold.h / 2);
    const s = strip.geometry.attributes.uv;
    const sd = this._stripUvDefault;
    for (let i = 0; i < s.count; i += 1) {
      const u = fold.uL + (fold.uR - fold.uL) * sd[i * 2];
      s.setXY(i, u, fold.vBot + (fold.vSole - fold.vBot) * sd[i * 2 + 1]);
    }
    s.needsUpdate = true;
    strip.visible = true;
  }

  /** Original uv.y of quad vertex i (captured before any fold remap). */
  _foldUvAt(i) {
    if (!this._foldUvDefault) {
      const uv = this.quad.geometry.attributes.uv;
      this._foldUvDefault = new Float32Array(uv.count);
      for (let j = 0; j < uv.count; j += 1) this._foldUvDefault[j] = uv.getY(j);
    }
    return this._foldUvDefault[i];
  }

  _resetQuadUv() {
    if (!this._foldUvDefault) return;
    const uv = this.quad.geometry.attributes.uv;
    for (let i = 0; i < uv.count; i += 1) uv.setY(i, this._foldUvDefault[i]);
    uv.needsUpdate = true;
  }

  _applyStrip() {
    if (this._foldStrip) return;
    const material = new THREE.MeshBasicMaterial({
      map: this.texture,
      toneMapped: false,
      // The folded floor leans slightly away from a standing viewer, so
      // render both faces and never lose the strip to backface culling.
      side: THREE.DoubleSide,
    });
    this._foldStrip = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), material);
    this._foldStrip.rotation.x = -Math.PI / 2;
    this._foldStrip.visible = false;
    // Keep pristine interleaved (u, v) per vertex — fold remaps must not
    // stack when the fold changes between photos.
    this._stripUvDefault = Float32Array.from(this._foldStrip.geometry.attributes.uv.array);
    this.parent.add(this._foldStrip);
  }

  /**
   * Apply a resolved VR mode ({projection, stereo, fovDeg}). 'flat' tears
   * down the sphere; anything else builds/updates the world-anchored sphere
   * and aligns the video's front with the viewer's current heading (yaw
   * only) so playback always starts facing the action.
   */
  applyMode(renderer, mode) {
    this.mode = mode || { projection: 'flat', stereo: 'mono', fovDeg: 0 };
    const flat = !this.mode.projection || this.mode.projection === 'flat';

    if (flat) {
      this._destroySphere();
      this.quad.visible = true;
      this._applyQuad(); // re-show the floor strip with the quad
      return;
    }

    const equirect = this.mode.projection === 'equirect180' || this.mode.projection === 'equirect360';
    const frag = equirect ? EQUIRECT_FRAG : FISHEYE_FRAG;

    if (this.sphere && this._sphereFrag !== frag) {
      this._destroySphere();
    }
    if (!this.sphere) {
      this._buildSphere(frag);
      this.sphere.rotation.y = this._headYaw(renderer);
    }

    const u = this.sphere.material.uniforms;
    u.tDiffuse.value = this.texture;
    u.uStereo.value = STEREO_CODE[this.mode.stereo] ?? 0;
    if (equirect) {
      u.uLonRange.value = this.mode.projection === 'equirect360' ? Math.PI * 2 : Math.PI;
    } else {
      u.uHalfFov.value = THREE.MathUtils.degToRad((this.mode.fovDeg || 200) / 2);
    }
    this.quad.visible = false;
    if (this._foldStrip) this._foldStrip.visible = false;
    this.sphere.visible = true;
  }

  /**
   * Keep the surround sphere centred on the viewer (position only — the
   * orientation stays fixed in the world, so looking around never drags
   * the video along). Call once per frame while an XR session presents.
   */
  recenter(renderer) {
    if (!this.sphere) return;
    try {
      const xrCam = renderer && renderer.xr && renderer.xr.isPresenting
        ? renderer.xr.getCamera()
        : null;
      if (!xrCam) return;
      xrCam.getWorldPosition(this._tmp);
      this.sphere.position.copy(this._tmp);
    } catch {
      // Frame-loop safety: a pose hiccup must never freeze the XR loop.
    }
  }

  /** Viewer's yaw (radians around world Y) from the presenting XR camera. */
  _headYaw(renderer) {
    try {
      const xrCam = renderer && renderer.xr && renderer.xr.isPresenting
        ? renderer.xr.getCamera()
        : null;
      if (!xrCam) return 0;
      const f = xrCam.getWorldDirection(this._tmp);
      const yaw = Math.atan2(-f.x, -f.z);
      return Number.isFinite(yaw) ? yaw : 0;
    } catch {
      return 0;
    }
  }

  _buildSphere(frag) {
    const material = new THREE.ShaderMaterial({
      uniforms: {
        tDiffuse: { value: this.texture },
        uStereo: { value: 0 },
        uEye: { value: 0 },
        uLonRange: { value: Math.PI * 2 },
        uHalfFov: { value: THREE.MathUtils.degToRad(100) },
      },
      vertexShader: SPHERE_VERT,
      fragmentShader: frag,
      side: THREE.BackSide,
      depthWrite: false,
      toneMapped: false,
    });

    // Per-eye half selection. renderer.xr.getCamera() returns the
    // ArrayCamera; during per-eye rendering the `camera` argument is that
    // eye's sub-camera — identity against cameras[1] means "right/bottom".
    material.onBeforeRender = (renderer, scene, cam) => {
      try {
        const xrCam = renderer.xr.getCamera();
        const sub = xrCam && xrCam.cameras;
        material.uniforms.uEye.value = sub && sub.length >= 2 && cam === sub[1] ? 1 : 0;
      } catch {
        material.uniforms.uEye.value = 0;
      }
    };

    // Coarse tessellation on purpose: the shader maps per-fragment, and the
    // sphere doubles as a raycast target for tap-to-toggle — fewer triangles
    // keep the per-frame raycasts cheap.
    this.sphere = new THREE.Mesh(new THREE.SphereGeometry(8, 24, 16), material);
    this._sphereFrag = frag;
    // World-anchored: parented to the world-fixed playback group, radius
    // 8 m (inside the 100 m far plane, outside every UI panel). Position is
    // a placeholder until the first recenter(); rotation stays fixed after
    // applyMode sets the opening yaw.
    this.sphere.position.set(0, 1.6, 0);
    this.parent.add(this.sphere);
  }

  _destroySphere() {
    if (!this.sphere) return;
    this.sphere.parent?.remove(this.sphere);
    this.sphere.geometry.dispose();
    this.sphere.material.dispose();
    this.sphere = null;
    this._sphereFrag = null;
  }

  dispose() {
    this._destroySphere();
    if (this._foldStrip) {
      this._foldStrip.parent?.remove(this._foldStrip);
      this._foldStrip.geometry.dispose();
      this._foldStrip.material.dispose();
      this._foldStrip = null;
      this._stripUvDefault = null;
    }
    this.quad.geometry.dispose();
    this.quad.material.dispose();
  }
}
