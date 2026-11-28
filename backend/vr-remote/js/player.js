/**
 * Flat-video playback for the VR client.
 *
 * The video decodes in a hidden HTMLVideoElement and is sampled onto a
 * Three.js VideoTexture — exactly the pattern WebXR samples use, since
 * XR sessions cannot composite a DOM <video>. The element is the single
 * source of truth the desktop mirrors: we attach the phone remote's own
 * RemoteSyncClient (clientKind='vr') so the desktop's sync engines bind to
 * OUR clock and connected funscript devices follow the headset. This is the
 * existing phone-as-controller protocol, unchanged.
 *
 * Autoplay caveat: a WebXR controller "select" does not reliably count as
 * DOM user activation, so we START with sound on (the Quest Browser has
 * plenty of engagement once VR was entered) and rely on play() rejecting
 * with NotAllowedError in the rare stricter case: the catch below then
 * retries muted rather than stalling on a still frame. The panel button
 * cycles 🔊 音声ON → 🔊 音声3D → 🔇 MUTE (see the audio section below).
 */

import * as THREE from '../vendor/three/three.module.js';
import { RemoteSyncClient } from '/remote/remote-sync.js';
import { nextAudioMode } from './util.js';

export class VideoPlayer {
  /**
   * @param {object} opts
   * @param {(msg:object)=>void} [opts.onServerMessage] device-status / script-* relay
   * @param {()=>void} [opts.onKicked] another device took over the session
   */
  constructor({ onServerMessage, onKicked } = {}) {
    this.video = document.createElement('video');
    this.video.playsInline = true;
    this.video.preload = 'auto';
    this.video.muted = false; // start with sound; play() falls back to muted if blocked

    this.texture = new THREE.VideoTexture(this.video);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.texture.minFilter = THREE.LinearFilter;
    this.texture.magFilter = THREE.LinearFilter;

    this.info = null;      // current video record from /api/remote/videos
    this.sync = null;
    this.lastError = null;
    this.policyMuted = false; // set when autoplay policy forced a muted start
    this.wsConnected = false; // sync socket open (device drive also needs the desktop app)

    // Audio modes (panel button cycle): 'stereo' (head-locked) →
    // 'spatial' (3D sound from TWO speakers at the screen's left and
    // right edges — a wide, hall-like stereo image) → 'muted'.
    // The Web Audio graph is created once at VR start (setupAudioGraph);
    // createMediaElementSource re-routes the element's output through it
    // PERMANENTLY, so the gain node — not video.muted — is authoritative
    // once the graph exists. video.muted mirrors the mode anyway so the
    // autoplay fallback in play() keeps working before the graph is up.
    this.audioMode = 'stereo';
    this._actx = null;
    this._audioSource = null;
    this._gain = null;
    this._splitter = null;
    this._pannerL = null;
    this._pannerR = null;
    this._spatialBlocked = false; // graph creation failed: hide the 3D step

    this._onServerMessage = onServerMessage || (() => {});
    this._onKicked = onKicked || (() => {});

    this.video.addEventListener('error', () => {
      this.lastError = this.video.error ? `再生できない形式です (${this.video.error.code})` : '再生エラー';
    });
  }

  get paused() { return this.video.paused; }
  get currentTime() { return this.video.currentTime || 0; }
  get duration() { return this.video.duration || this.info?.duration || 0; }
  get muted() { return this.video.muted; }

  /** Load (and start) a video record; previous playback is torn down. */
  open(videoRecord) {
    this.close();
    this.info = videoRecord;
    this.lastError = null;
    this.policyMuted = false;
    this.video.src = videoRecord.streamUrl || '';
    this.video.load();

    this.sync = new RemoteSyncClient({
      video: this.video,
      videoId: videoRecord.id,
      clientKind: 'vr',
      onServerMessage: this._onServerMessage,
      onKicked: this._onKicked,
      onOpen: () => { this.wsConnected = true; },
      onClose: () => { this.wsConnected = false; },
    });
    this.sync.start();

    this.play();
  }

  /** Start/resume. Never throws — rejections are recorded in lastError. */
  play() {
    this._resumeCtx(); // after a re-entered VR session the context is suspended
    const p = this.video.play();
    if (p && typeof p.catch === 'function') {
      p.catch((err) => {
        // Most likely autoplay policy after an unmute: retry muted so the
        // headset keeps playing rather than freezing on a still frame.
        if (!this.video.muted) {
          this.video.muted = true;
          this.policyMuted = true; // autoplay policy blocked sound; main.js surfaces a toast
          if (this._gain) {
            // The graph (not video.muted) is audible output once routed —
            // mute it too, and mirror the mode so the button shows MUTE.
            this._gain.gain.value = 0;
            this.audioMode = 'muted';
          }
          const retry = this.video.play();
          if (retry && typeof retry.catch === 'function') {
            retry.catch(() => { this.lastError = '再生を再開できません'; });
          }
        } else {
          this.lastError = '再生を開始できません';
        }
        void err;
      });
    }
  }

  pause() { this.video.pause(); }

  toggle() {
    if (this.video.paused) this.play();
    else this.video.pause();
  }

  // -------------------------------------------------------------------------
  // Audio modes: 音声ON (stereo, head-locked) → 音声3D (spatial, two
  // speakers at the screen's left and right edges) → MUTE.
  //
  // Web Audio graph (built once, at the DOM [VR を開始] click — an XR
  // controller select is NOT reliable user activation, and a suspended
  // AudioContext means TOTAL silence because createMediaElementSource has
  // already cut the element's own output):
  //
  //   media element → gain ────────────────────────→ destination  ('stereo')
  //   media element → gain → splitter → L → pannerL → destination ('spatial')
  //                                └───→ R → pannerR → destination
  //
  // The splitter keeps the recording's stereo image: the LEFT channel
  // sounds from the screen's left edge, the RIGHT channel from its right
  // edge (mono content up-mixes to both, 5.1 down-mixes to stereo first),
  // which is what widens the sound out like a hall.
  //
  // The graph rides the REUSED <video> element, so it survives close() and
  // whole XR sessions; suspendAudio() only parks the context between them.
  // -------------------------------------------------------------------------

  /** Shared panner tuning — both speakers use the same gentle curve. */
  _makePanner(ctx) {
    const p = ctx.createPanner();
    p.panningModel = 'HRTF';
    // Gentle distance curve: the thumbstick moves the screen between
    // 0.5 m and 4 m — the volume must not swing with that.
    p.distanceModel = 'inverse';
    p.refDistance = 3;
    p.maxDistance = 50;
    p.rolloffFactor = 0.3;
    return p;
  }

  /**
   * Create the audio graph. Call from the DOM click that starts the XR
   * session (user activation). Idempotent and never throws.
   * @returns {boolean} true when spatial audio is available.
   */
  setupAudioGraph() {
    if (this._actx) {
      this._resumeCtx(); // a re-entered session left the context suspended
      return !this._spatialBlocked;
    }
    try {
      const Ctor = window.AudioContext || window.webkitAudioContext;
      if (!Ctor) throw new Error('no AudioContext');
      const ctx = new Ctor();
      const source = ctx.createMediaElementSource(this.video);
      const gain = ctx.createGain();
      const splitter = ctx.createChannelSplitter(2);
      const pannerL = this._makePanner(ctx);
      const pannerR = this._makePanner(ctx);
      gain.gain.value = this.audioMode === 'muted' ? 0 : 1;
      source.connect(gain);
      gain.connect(this.audioMode === 'spatial' ? splitter : ctx.destination);
      splitter.connect(pannerL, 0); // left channel → screen's left edge
      splitter.connect(pannerR, 1); // right channel → screen's right edge
      pannerL.connect(ctx.destination);
      pannerR.connect(ctx.destination);
      this._actx = ctx;
      this._audioSource = source;
      this._gain = gain;
      this._splitter = splitter;
      this._pannerL = pannerL;
      this._pannerR = pannerR;
      this._resumeCtx();
      return true;
    } catch {
      this._spatialBlocked = true;
      this._actx = null;
      this._gain = null;
      this._splitter = null;
      this._pannerL = null;
      this._pannerR = null;
      return false;
    }
  }

  /**
   * Apply an audio mode; returns the APPLIED mode (spatial degrades to
   * stereo when the graph is unavailable). Never throws.
   */
  setAudioMode(mode) {
    if (mode !== 'stereo' && mode !== 'spatial' && mode !== 'muted') mode = 'stereo';
    if (mode === 'spatial' && (!this._actx || this._spatialBlocked)) mode = 'stereo';
    this.audioMode = mode;
    this.policyMuted = false; // an explicit choice supersedes the policy hint
    this.video.muted = mode === 'muted';
    if (this._gain) {
      this._gain.gain.value = mode === 'muted' ? 0 : 1;
      try {
        this._gain.disconnect();
        this._gain.connect(mode === 'spatial' ? this._splitter : this._actx.destination);
      } catch { /* keep the previous routing */ }
    }
    if (mode !== 'muted') {
      this._resumeCtx();
      if (this.video.paused) this.play();
    }
    return mode;
  }

  /** Panel button: cycle 音声ON → 音声3D → MUTE. Returns the applied mode. */
  cycleAudioMode() {
    const spatialAvailable = !!this._actx && !this._spatialBlocked;
    return this.setAudioMode(nextAudioMode(this.audioMode, spatialAvailable));
  }

  /**
   * Per-XR-frame spatial feed while mode is 'spatial': listener = XR head
   * pose, panners = world positions of the screen's LEFT and RIGHT edges
   * (main.js derives them from the quad's matrix, so they track thumbstick
   * placement, scale and re-centering). Positions use the AudioParam
   * setters when present (deprecation-safe setPosition fallback for older
   * engines). Caller passes plain vectors (no THREE dependency here) and
   * wraps this in try/catch.
   */
  updateSpatialAudio(camPos, camFwd, camUp, leftPos, rightPos) {
    const ctx = this._actx;
    if (!ctx || this.audioMode !== 'spatial') return;
    const l = ctx.listener;
    if (l.positionX) {
      l.positionX.value = camPos.x;
      l.positionY.value = camPos.y;
      l.positionZ.value = camPos.z;
      l.forwardX.value = camFwd.x;
      l.forwardY.value = camFwd.y;
      l.forwardZ.value = camFwd.z;
      l.upX.value = camUp.x;
      l.upY.value = camUp.y;
      l.upZ.value = camUp.z;
    } else {
      l.setPosition(camPos.x, camPos.y, camPos.z);
      l.setOrientation(camFwd.x, camFwd.y, camFwd.z, camUp.x, camUp.y, camUp.z);
    }
    const setPos = (p, v) => {
      if (p.positionX) {
        p.positionX.value = v.x;
        p.positionY.value = v.y;
        p.positionZ.value = v.z;
      } else {
        p.setPosition(v.x, v.y, v.z);
      }
    };
    setPos(this._pannerL, leftPos);
    setPos(this._pannerR, rightPos);
  }

  _resumeCtx() {
    const ctx = this._actx;
    if (!ctx || ctx.state !== 'suspended') return;
    try {
      const p = ctx.resume();
      if (p && p.catch) p.catch(() => { /* needs activation; the button click retries */ });
    } catch { /* ignore */ }
  }

  /** Park the audio context between VR sessions (graph itself survives). */
  suspendAudio() {
    const ctx = this._actx;
    if (!ctx || ctx.state !== 'running') return;
    try {
      const p = ctx.suspend();
      if (p && p.catch) p.catch(() => { /* ignore */ });
    } catch { /* ignore */ }
  }

  seekBy(seconds) {
    const dur = this.duration;
    const next = Math.max(0, Math.min(dur || Infinity, this.currentTime + seconds));
    this.video.currentTime = next;
  }

  seekTo(fraction) {
    const dur = this.duration;
    if (!dur) return;
    this.video.currentTime = Math.max(0, Math.min(dur, dur * fraction));
  }

  close() {
    if (this.sync) {
      this.sync.stop();
      this.sync = null;
    }
    this.wsConnected = false;
    try { this.video.pause(); } catch { /* ignore */ }
    this.video.removeAttribute('src');
    this.video.load();
    this.info = null;
    this.lastError = null;
  }

  dispose() {
    this.close();
    this.texture.dispose();
  }
}
