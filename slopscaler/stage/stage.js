// Plays a whole measured scene with toy characters and sets. The app owns this file: cuts, framing, faces, bodies.
// Characters (cast/A.js ...) and sets (sets/S1.js ...) are small design modules written by the local model.
import * as THREE from 'three';
import * as K from './kit.js';

const H = 10, clamp = (v, a, b) => Math.min(b, Math.max(a, v)), mix = (a, b, w) => a + (b - a) * w;
const query = new URLSearchParams(location.search);
const color = (c, d) => { try { const x = new THREE.Color(c ?? d); return Number.isFinite(x.r) ? x : new THREE.Color(d); } catch { return new THREE.Color(d); } };
const capsule = (...a) => Array.isArray(a[0]?.[0]) ? capsule(...a[0].slice(0, 2), ...a.slice(1)) : typeof a[0] === 'number' ? K.capsule(a.slice(0, 3), a.slice(3, 6), ...a.slice(6)) : K.capsule(...a);
const tube = (p, ...a) => K.tube(p.map(q => Array.isArray(q) ? q : [q.x, q.y, q.z]), ...a);
const finite = (v, d) => Number.isFinite(v) ? v : d;

// ---------------------------------------------------------------- character: the T a design module receives
export class Toy {
  constructor() {
    this.THREE = THREE; this.K = K; this.head = new THREE.Group(); this.body = new THREE.Group(); this.prop = new THREE.Group();
    this.face = new THREE.Group(); this.c = { top: 0x555566, bottom: 0x333338, shoes: 0x222222, hand: null }; this.eyeList = []; this.brows = [];
    for (const n of ['skin', 'cloth', 'shiny', 'blob', 'capsule', 'roundBox', 'lathe', 'tube']) this[n] = K[n]; this.capsule = capsule; this.tube = tube;
  }
  skull(o = {}) {
    this.w = clamp(finite(o.w, 1), .75, 1.35); this.h = clamp(finite(o.h, 1.25), .95, 1.6); this.d = clamp(finite(o.d, 1), .8, 1.3);
    this.skinColor = color(o.color, 0xe0a880); this.skinMat = K.skin(this.skinColor, { rough: .5 });
    const bulges = (o.bulges ?? []).filter(b => Array.isArray(b?.dir)).map(b => ({ dir: b.dir, amount: clamp(finite(b.amount, .1), -.2, .25), width: clamp(finite(b.width, .35), .15, .8) }));
    this.skullMesh = K.blob(this.w, this.h, this.d, this.skinMat, { bulges }); this.head.add(this.skullMesh); this.head.add(this.face);
    this.skullMesh.updateWorldMatrix(true, true); const rc = new THREE.Raycaster(), n = 48; this.grid = []; this.n = n;
    for (let j = 0; j <= n; j++) for (let i = 0; i <= n; i++) {
      rc.set(new THREE.Vector3((i / n * 2 - 1) * this.w * 1.15, (j / n * 2 - 1) * this.h * 1.15, 9), new THREE.Vector3(0, 0, -1));
      this.grid.push(rc.intersectObject(this.skullMesh)[0]?.point.z ?? -.1);
    }
    return this.skullMesh;
  }
  need() { if (!this.skullMesh) this.skull(); }
  z(x, y) {   // height of the skin at (x, y)
    this.need(); const n = this.n, u = clamp((x / (this.w * 1.15) + 1) / 2 * n, 0, n - .001), v = clamp((y / (this.h * 1.15) + 1) / 2 * n, 0, n - .001);
    const i = Math.floor(u), j = Math.floor(v), g = (a, b) => this.grid[b * (n + 1) + a];
    return mix(mix(g(i, j), g(i + 1, j), u - i), mix(g(i, j + 1), g(i + 1, j + 1), u - i), v - j);
  }
  onFace(mesh, x, y, lift = 0) { mesh.position.set(x, y, this.z(x, y) + lift); this.head.add(mesh); return mesh; }
  eyes(o = {}) {
    this.need(); const R = this.eyeR = clamp(finite(o.r, .22), .15, .32), gap = clamp(finite(o.gap, .8), R * 2.3, this.w * 1.25), y = this.eyeY = clamp(finite(o.y, .15), -.2, .5);
    const white = K.shiny(0xf7f4ee, { rough: .25 }), iris = K.shiny(color(o.iris, 0x4a3020)), pupil = K.shiny(0x050505);
    const lidMat = K.skin(color(o.lid, this.skinColor.clone().multiplyScalar(.86)));
    this.eyeGap = gap;
    this.eyeList = [-1, 1].map(s => {
      const e = new THREE.Group(); e.position.set(s * gap / 2, y, this.z(s * gap / 2, y) - R * .3); e.rotation.y = s * .12;
      const dome = (r, t0, t1, m) => new THREE.Mesh(new THREE.SphereGeometry(R * r, 32, 20, 0, Math.PI * 2, t0, t1), m);
      const look = new THREE.Group(); for (const [r, t, m] of [[1.005, .62, iris], [1.015, .34, pupil], [1.02, .1, white]]) { const c = dome(r, 0, t, m); c.rotation.x = Math.PI / 2; if (m === white) c.rotation.x -= .32, c.rotation.z = -.3; look.add(c); }
      const up = dome(1.09, 0, Math.PI / 2, lidMat), lo = dome(1.06, Math.PI / 2, Math.PI / 2, lidMat);
      e.add(dome(1, 0, Math.PI, white), look, up, lo); this.face.add(e); return { look, up, lo };
    });
    const bm = K.cloth(color(o.brow, 0x3a2a20)), br = clamp(finite(o.browR, .06), .03, .12), by = this.browY = y + R + clamp(finite(o.browLift, .14), .06, .35);
    for (const b of this.brows) this.face.remove(b.g);
    this.brows = [-1, 1].map(s => {
      const g = new THREE.Group(), cx = s * gap * .52, len = gap * .36, pts = [-1, -.5, 0, .5, 1].map(u => [u * len, .05 * (1 - u * u), this.z(cx + u * len, by) - this.z(cx, by)]);
      g.add(K.tube(pts, br, bm, 20)); for (const p of [pts[0], pts[4]]) { const b = K.blob(br, br, br, bm, { seg: 12 }); b.position.set(...p); g.add(b); }
      g.position.set(cx, by, this.z(cx, by) + br * .5); this.face.add(g); return { g, s, y: by, x: cx, br };
    });
  }
  nose(o = {}) {
    this.need(); const w = clamp(finite(o.w, .2), .08, .45), h = clamp(finite(o.h, .3), .1, .55), d = clamp(finite(o.d, .3), .1, .6), y = clamp(finite(o.y, -.15), -.5, .1);
    const m = K.blob(w, h, d, this.skinMat, { bulges: [{ dir: [0, -.7, .7], amount: .22, width: .5 }] }); m.position.set(0, y, this.z(0, y) + d * .3); this.head.add(m); return m;
  }
  ears(o = {}) {
    this.need(); const s0 = clamp(finite(o.size, .28), .1, .6), y = clamp(finite(o.y, 0), -.5, .4);
    for (const s of [-1, 1]) { const e = K.blob(s0 * .4, s0, s0 * .6, this.skinMat); e.position.set(s * this.w * .98, y, -.05); e.rotation.set(0, s * -.4, s * -.1); this.head.add(e); }
  }
  mouth(o = {}) {
    this.need(); this.m = { y: clamp(finite(o.y, -.62), -this.h * .72, -.3), w: clamp(finite(o.w, .75), .35, 1.2), r: clamp(finite(o.lipR, .045), .02, .09), lip: K.skin(color(o.lip, 0xa8584e), { rough: .4 }) };
    this.dark = new THREE.MeshBasicMaterial({ color: 0x2a0a0a, side: 2 }); this.white = new THREE.MeshStandardMaterial({ color: 0xf6f1e4, roughness: .3, side: 2 });
    this.mouthG = new THREE.Group(); this.face.add(this.mouthG);
  }
  glasses(o = {}) {   // solid dark lenses or clear frames sitting on the nose
    this.need(); if (!this.eyeList.length) this.eyes(); const r = clamp(finite(o.r, .38), .2, .6), g = new THREE.Group(), x = clamp(finite(o.gap, r * 2.15), r * 1.9, 1.5) / 2, y = this.eyeY, z = Math.max(this.z(0, y), this.z(x, y)) + this.eyeR * .75;
    const frame = K.shiny(color(o.frame, 0x151515)), sy = clamp(finite(o.squash, .85), .5, 1.2);
    for (const s of [-1, 1]) {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(r, r * .16, 16, 40), frame), e = new THREE.Group(); e.add(ring);
      if (o.lens !== undefined && o.lens !== null) { const l = new THREE.Mesh(new THREE.SphereGeometry(r * .98, 32, 20), K.shiny(color(o.lens, 0x2a1512), { rough: .08 })); l.scale.z = .22; e.add(l); this.shades = true; }
      e.scale.y = sy; e.position.set(s * x, y, z); e.rotation.y = s * .18; g.add(e);
      g.add(K.tube([[s * (x + r), y, z - .05], [s * (this.w * 1.04), y + .02, z * .55], [s * this.w * 1.02, y, -.1]], r * .11, frame, 16));
    }
    g.add(K.tube([[-(x - r * .95), y + .05, z + .02], [0, y + .1, z + .06], [x - r * .95, y + .05, z + .02]], r * .12, frame, 12)); this.face.add(g); this.glassesG = g;
  }
  colors(o = {}) { for (const k of ['top', 'bottom', 'shoes', 'hand']) if (o[k] !== undefined && o[k] !== null) this.c[k] = o[k]; }
  finish() { this.need(); if (!this.eyeList.length) this.eyes(); if (!this.m) this.mouth(); this.pose({}); this.hand = K.skin(color(this.c.hand, this.skinColor)); this.top = K.cloth(color(this.c.top, 0x555566)); this.bottom = K.cloth(color(this.c.bottom, 0x333338)); this.shoes = K.cloth(color(this.c.shoes, 0x222222)); return this; }
  pose(p) {
    this.eyeList.forEach((E, i) => { const s = i ? 'R' : 'L', open = clamp(p['lid' + s] ?? 1, 0, 1), low = clamp(p['low' + s] ?? 0, 0, 1), lk = p.look ?? [0, 0];
      E.up.rotation.x = 1.5708 - open * 2.35; E.lo.rotation.x = 1.0 - low * .75; E.look.rotation.set(-lk[1] * .4, lk[0] * .5, 0); });
    this.brows.forEach((b, i) => { const v = clamp((i ? p.browR : p.browL) ?? 0, -1.6, 1.8), y = b.y + (v > 0 ? v * .13 : v * .07); b.g.position.set(b.x, y, this.z(b.x, y) + b.br * .5); b.g.rotation.z = b.s * (v < 0 ? -v * .22 : -v * .05) + (p.browTilt ?? 0) * -.12 * b.s; });
    const M = this.m, G = this.mouthG; for (const c of [...G.children]) { G.remove(c); c.geometry.dispose(); }
    const sm = clamp(p.smile ?? 0, -1, 1), as = clamp(p.asym ?? 0, -1, 1), pr = clamp(p.press ?? 0, 0, 1), w = M.w * clamp(p.mouthW ?? 1, .7, 1.25) * (1 + .18 * Math.max(0, sm)) * (1 - .1 * pr);
    const gap = Math.max(clamp(p.open ?? 0, 0, 1) * .42 * (1 - .8 * pr), sm > .45 ? (sm - .45) * .3 * (1 - pr) : 0), N = 24, up = [], lo = [], pos = [], tooth = [];
    for (let i = 0; i <= N; i++) {
      const u = i / N * 2 - 1, x = u * w / 2, a = 1 - u * u, base = M.y + (sm * .3 * u * u - sm * .07) * M.w + as * .09 * u * M.w;
      const yu = base + gap * .28 * a, yl = base - gap * .72 * Math.sqrt(a); up.push([x, yu, this.z(x, yu) + .035]); lo.push([x, yl, this.z(x, yl) + .035]);
      const yt = Math.max(yl, yu - .15 * Math.sqrt(a)); pos.push(x, yu, this.z(x, yu) + .02, x, yl, this.z(x, yl) + .02); tooth.push(x, yu, this.z(x, yu) + .04, x, yt, this.z(x, yt) + .04);
    }
    const strip = (a, m) => { const g = new THREE.BufferGeometry(), idx = []; for (let i = 0; i < N; i++) idx.push(2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 2, 2 * i + 1, 2 * i + 3); g.setAttribute('position', new THREE.Float32BufferAttribute(a, 3)); g.setIndex(idx); g.computeVertexNormals(); G.add(new THREE.Mesh(g, m)); };
    if (gap > .02) { strip(pos, this.dark); strip(tooth, this.white); G.add(K.tube(lo, M.r, M.lip, 28)); }
    G.add(K.tube(up, M.r, M.lip, 28));
  }
  faults() {   // mechanical design check: does something the model added hide the eyes or mouth?
    const out = [], rc = new THREE.Raycaster(); this.head.updateWorldMatrix(true, true);
    const own = o => { for (let p = o; p; p = p.parent) if (p === this.face) return true; return o === this.skullMesh; };
    const spots = [['left eye', -this.eyeGap / 2, this.eyeY], ['right eye', this.eyeGap / 2, this.eyeY], ['mouth', 0, this.m.y - .03]];
    if (!this.shades) spots.push(['left eyebrow', this.brows[0].x, this.browY], ['right eyebrow', this.brows[1].x, this.browY]);
    for (const [name, x, y] of spots) { rc.set(new THREE.Vector3(x, y, 20), new THREE.Vector3(0, 0, -1)); const hit = rc.intersectObject(this.head, true)[0];
      if (hit && !own(hit.object)) { const q = hit.object.getWorldPosition(new THREE.Vector3()); out.push(`the part you placed at (${q.x.toFixed(2)}, ${q.y.toFixed(2)}, ${q.z.toFixed(2)}) covers the ${name} at (${x.toFixed(2)}, ${y.toFixed(2)}); move it or make it smaller`); } }
    return out;
  }
}

// a plain toy for background people and for any design that fails: colours and headwear only
export function plainToy(o = {}) {
  const T = new Toy(), hair = K.cloth(color(o.hair, 0x4a3526)); T.skull({ color: o.skin ?? 0xe3ad88 }); T.eyes({ brow: o.hair }); T.nose({}); T.ears({}); T.mouth({});
  const add = (m, x, y, z) => { m.position.set(x, y, z); T.head.add(m); };
  if (o.headwear && o.headwear !== 'none') { const c = K.cloth(color(o.hat, 0x888888)); add(K.blob(1.12, .8, 1.12, c), 0, .82, -.12); if (o.headwear === 'hood') add(K.blob(1.25, 1.42, .85, c), 0, .02, -.5); }
  else { add(K.blob(1.1, .72, 1.1, hair), 0, .82, -.18); add(K.blob(1.1, 1.0, .7, hair), 0, .2, -.55); if (o.long) for (const s of [-1, 1]) add(K.blob(.3, .95, .5, hair), s * 1, -.35, -.2); }
  if (o.shades) T.glasses({ lens: 0x201010 });
  T.colors(o); const top = K.cloth(color(o.top, 0x666677)); const t = K.blob(2.0, 1.9, 1.05, top); t.position.set(0, -2.1, 0); T.body.add(t); return T.finish();
}

// ---------------------------------------------------------------- set: the S a design module receives
export class Place {
  constructor(W) { this.THREE = THREE; this.K = K; this.W = W; this.H = H; this.group = new THREE.Group(); this.sun = 0xfff4e2; this.near = new THREE.Group(); for (const n of ['skin', 'cloth', 'shiny', 'blob', 'capsule', 'roundBox', 'lathe', 'tube']) this[n] = K[n]; this.capsule = capsule; this.tube = tube; }
  add(m, x, y, z) { if (x !== undefined) m.position.set(x, y ?? 0, z ?? -8); this.group.add(m); return m; }
  front(m, x, y, z) { if (x !== undefined) m.position.set(x, y ?? 0, z ?? 0); this.near.add(m); return m; }   // stands before the people
  sky(top, bottom) {
    const g = new THREE.PlaneGeometry(this.W * 1.3, H * 1.3, 1, 12), a = color(top, 0x6fa8dc), b = color(bottom ?? top, 0xcfe4f5), cs = [], p = g.attributes.position;
    for (let i = 0; i < p.count; i++) { const c = b.clone().lerp(a, clamp(p.getY(i) / H + .5, 0, 1)); cs.push(c.r, c.g, c.b); }
    g.setAttribute('color', new THREE.Float32BufferAttribute(cs, 3)); const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false })); m.position.z = -30; m.userData.sky = true; this.group.add(m);
  }
  before(spec) {   // put what stands before the people where this shot has it: its top edge at spec.top, and never higher than the chest
    const b = new THREE.Box3().setFromObject(this.near); if (!spec || b.isEmpty()) return null;
    const parts = this.near.children.map(m => new THREE.Box3().setFromObject(m)), main = parts.reduce((a, c) => (c.max.x - c.min.x) * (c.max.y - c.min.y) > (a.max.x - a.min.x) * (a.max.y - a.min.y) ? c : a);   // the table, not the bottle on it
    const g = new THREE.Group(), flat = Math.min(1, 3 / Math.max(.01, b.max.z - b.min.z)); g.add(this.near); this.near.scale.z = flat;
    this.near.position.set(0, (.5 - clamp(spec.top, .45, .95)) * H - main.max.y, 24 - b.max.z * flat); return g;
  }
  finish() { this.group.updateWorldMatrix(true, true); const b = new THREE.Box3(); for (const c of [...this.group.children]) { if (c.userData.sky) continue; b.setFromObject(c); if (b.max.z > -4) c.position.z -= b.max.z + 4; if (b.min.z < -28) c.position.z += -28 - b.min.z > 20 ? 0 : -28 - b.min.z; } return this; }
}

// ---------------------------------------------------------------- playback
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }); document.body.append(renderer.domElement);
const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-8, 8, 5, -5, .1, 100); camera.position.z = 40;
const light = K.look(renderer, scene, { bg: 0x9fc3e0, exposure: 1.0, key: 0xfff4e2, keyI: 2.3, fill: 0xdce8ff, fillI: .8, rim: 0xffffff, rimI: 1.5, hemi: .75, keyDir: [-5, 8, 12] });
Object.assign(light.key.shadow.camera, { left: -13, right: 13, top: 11, bottom: -11, near: .5, far: 60 }); light.key.shadow.camera.updateProjectionMatrix(); light.key.shadow.mapSize.set(2048, 2048);

// a squint narrows the eyes but never shuts them; only a real blink, both eyes together, closes them
const lids = (l, r) => { const both = Math.max(l, r); if (both < .22) return [both, both]; return apart(l, r, 1.5).map(v => .66 + .32 * clamp(v, 0, 1)); };
const apart = (a, b, g) => { const m = (a + b) / 2; return [m + (a - m) * g, m + (b - m) * g]; };
function acted(k, pitch) {   // push measured values far enough to read on a toy
  const f = { ...k }; [f.browL, f.browR] = apart(f.browL ?? 0, f.browR ?? 0, 1.7).map(v => clamp(v * 1.4, -1.6, 1.8));
  [f.lidL, f.lidR] = lids(f.lidL ?? 1, f.lidR ?? 1); [f.lowL, f.lowR] = [f.lowL ?? 0, f.lowR ?? 0].map(v => .4 * clamp(v, 0, 1));
  f.look = [clamp(f.look?.[0] ?? 0, -1, 1), clamp(pitch, -1, 1)]; f.open = clamp((f.open ?? 0) * 2.5, 0, 1); f.asym = clamp((f.asym ?? 0) * 1.7, -1, 1); return f;
}
function blend(a, b, w) { if (typeof a === 'number') return typeof b === 'number' ? mix(a, b, w) : a; if (Array.isArray(a)) return a.map((v, i) => blend(v, b?.[i], w)); if (a && typeof a === 'object') return Object.fromEntries(Object.keys(a).map(k => [k, blend(a[k], b?.[k], w)])); return a; }
function sample(keys, t) {   // keys: [{t, ...}]; null when the person has not been seen for half a second
  let i = 0; while (i + 1 < keys.length && keys[i + 1].t <= t) i++; const a = keys[i], b = keys[i + 1];
  if (t < a.t - .5 || (!b && t > a.t + .5) || (b && b.t - a.t > 1 && t > a.t + .5 && t < b.t - .1)) return null;
  return b && t > a.t ? blend(a, b, clamp((t - a.t) / (b.t - a.t), 0, 1)) : a;
}
function stretch(mesh, a, b, r) { const d = b.clone().sub(a), L = Math.max(.01, d.length()); mesh.position.copy(a).add(b).multiplyScalar(.5); mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize()); mesh.scale.set(r, L / 2 + r * .6, r); }
const V = (x, y, z) => new THREE.Vector3(x, y, z);

class Actor {   // one person in one shot
  constructor(toy, data, wide, W, depth) { this.T = toy; this.d = data; this.wide = wide; this.W = W; this.z = depth; this.g = new THREE.Group(); this.g.add(toy.head); const ball = m => { const b = K.blob(1, 1, 1, m, { seg: 24 }); this.g.add(b); return b; };
    this.neck = ball(toy.skinMat);
    if (wide) { this.suit = toy.body.children.length && data.who ? toy.body : null; if (this.suit) this.g.add(this.suit);
      this.torso = K.roundBox(2, 2, 1.3, .55, toy.top); this.hips = ball(toy.bottom); this.g.add(this.torso); this.limbs = [0, 1].map(() => ({ ua: ball(toy.top), fa: ball(toy.top), hand: ball(toy.hand), th: ball(toy.bottom), sh: ball(toy.bottom), foot: ball(toy.shoes) })); }
    else { this.g.add(toy.body); this.limbs = [0, 1].map(() => ({ ua: ball(toy.top), fa: ball(toy.top), hand: ball(toy.hand) })); this.g.add(toy.prop); }
  }
  fit() {   // how big this person really is; it changes only when the skeleton and the outline agree
    const med = a => { const b = [...a].sort((x, y) => x - y); return b[b.length >> 1]; }, ks = this.d.keys, js = ks.filter(k => k.joints), W = this.W;
    const tall = k => (k.box[3] - k.box[1]) * H, torso = k => { const j = k.joints, m = (a, b) => [(j[a][0] + j[b][0]) / 2 * W, (j[a][1] + j[b][1]) / 2 * H], s = m(11, 12), q = m(23, 24); return Math.hypot(s[0] - q[0], s[1] - q[1]); };
    const T = js.length ? med(js.map(torso)) : 0, B = med(ks.map(tall)), shape = med(ks.map(k => (k.box[2] - k.box[0]) * W / tall(k)));
    const hips = js.length > 0 && med(js.map(k => Math.min(k.joints[23][2], k.joints[24][2]))) > .7;
    const now = t => { const near = ks.filter(k => Math.abs(k.t - t) < 1.5), nj = near.filter(k => k.joints), b = near.length ? med(near.map(tall)) / B : 1, j = nj.length ? med(nj.map(torso)) / T : b;
      return (b - 1) * (j - 1) <= 0 ? 1 : clamp(Math.abs(b - 1) < Math.abs(j - 1) ? b : j, .6, 1.7); };
    return { hips, whole: clamp(shape / .3, 1.3, 2.3), torso: t => T * now(t), tall: t => B * now(t) };   // whole: a wide outline is only the top of somebody
  }
  at(j) { return V((j[0] - .5) * this.W, (.5 - j[1]) * H, 0); }
  draw(t) { const k = sample(this.d.keys, t); this.g.visible = !!k; if (!k) return; if (!this.wide) return this.close(k); if (k.act?.pose === 'lie') return this.flat(k, t); this.g.rotation.z = this.g.position.x = 0; this.full(k, t); }
  flat(k, t) {   // somebody who lies: the standing figure, drawn round the origin and laid on its side, head to the left
    const [l, u, r, d] = k.box, long = Math.min(9.4, Math.max((r - l) * this.W, (d - u) * H)), w = long * .4 / this.W, h = long / H;
    this.full({ z: k.z, box: [.5 - w / 2, .5 - h / 2, .5 + w / 2, .5 + h / 2], act: { ...k.act, pose: 'stand', faces: 'viewer' } }, k.act.dead ? 0 : t);
    if (k.act.dead) this.T.pose({ smile: 0, lidL: 0, lidR: 0 });
    this.g.rotation.z = Math.PI / 2; this.g.position.set(((l + r) / 2 - .5) * this.W, (.5 - (u + d) / 2) * H, 27);   // on top of a bed or coffin, not under it
  }
  close(k) {
    const T = this.T, b = k.box, h = k.head, r = Math.PI / 180 * 1.5, s = (b[3] - b[1]) * H * 1.4 / (2 * T.h), x = ((b[0] + b[2]) / 2 - .5) * this.W, chin = (.5 - b[3]) * H;
    T.head.scale.setScalar(s); T.head.rotation.set(h.pitch * r, h.yaw * r, h.roll * r, 'YXZ'); let y = chin + T.h * s * .97; y = Math.max(y, -H / 2 + T.h * s * 1.12); y = Math.min(y, H / 2 - T.h * s * .82);
    T.head.position.set(x, y, this.z + 2); T.pose(acted(k.kit, h.pitch * r));
    const X = this.rest ??= { x, y, s }; const bx = mix(X.x, x, .75), by = mix(X.y, y, .55) - T.h * X.s * .98, bs = X.s;
    T.body.scale.setScalar(bs); T.body.position.set(bx, by, this.z - 1.2 * bs); T.body.rotation.set(0, h.yaw * r * .3, clamp((x - X.x) * -.03, -.12, .12));
    stretch(this.neck, V(bx, by - .5 * bs, this.z - .9 * bs), V(x, y - .55 * T.h * s, this.z + 2 - .35 * s), .4 * bs);
    let held = false; this.limbs.forEach((L, i) => { const j = k.joints, w = j?.[15 + i], up = w && w[2] > .3 && w[1] < 1.3; L.ua.visible = L.fa.visible = L.hand.visible = !!up; if (!up) return;
      const sx = j[11 + i][0] < j[12 - i][0] ? -1 : 1, S = V(bx + sx * 1.6 * bs, by - 1.1 * bs, this.z), W0 = this.at(w).setZ(this.z + 3), E = S.clone().add(W0).multiplyScalar(.5).add(V(sx * .5 * bs, -.9 * bs, .5));
      stretch(L.ua, S, E, .5 * bs); stretch(L.fa, E, W0, .4 * bs); L.hand.position.copy(W0); L.hand.scale.setScalar(.42 * bs); if (!held) { held = true; T.prop.position.copy(W0); T.prop.position.z += .3 * bs; T.prop.scale.setScalar(bs); } });
    T.prop.visible = held;
  }
  full(k, t) {
    if (k.head && Math.abs(k.head.yaw) < 40) k = { ...k, act: { ...(k.act ?? { pose: 'stand' }), faces: 'viewer' } };   // the tracked face knows better than the note
    const T = this.T, z = k.z ?? this.z; if (T.glassesG && !T.shades && typeof k.act?.glasses === 'boolean') T.glassesG.visible = k.act.glasses;   // clear glasses come on and off
    const F = this.F ??= this.fit(), played = !!k.played, legless = this.d.legs === false && k.act?.pose !== 'lie' && !played, whole = F.tall(t) * F.whole;
    let j = k.joints, B = k.box, sway = Math.sin(t * 2.1 + this.z * 5) * .02;
    if (!j) { const w = B[2] - B[0], h = legless ? whole / H : (B[3] - B[1]) * (k.act && B[3] > .97 ? 1.35 : 1),   // cut off by the frame: the legs go on below it
       cx = (B[0] + B[2]) / 2 + sway * w; j = Array.from({ length: 33 }, () => [cx, B[1] + h * .18, 1]); const set = (i, x, y) => { j[i] = [cx + x * w, B[1] + y * h, 1]; };
      const A = k.act, f = A?.faces === 'left' ? -1 : A?.faces === 'right' ? 1 : 0, low = A ? A.pose !== 'stand' : false, tall = A ? !low : h * H > 1.3 * w * this.W;
      if (A) for (const [i, s] of [[0, -1], [1, 1]]) { const g = f ? .55 : 1;   // the model said how this person stands or sits
        set(11 + i, s * .26 * g, .32); set(13 + i, s * .36 * g + f * .08, .5); set(15 + i, s * .16 * g + f * .3, low ? .6 : .56); set(23 + i, s * .16 * g - f * (low ? .12 : 0), low ? .72 : .62); set(25 + i, s * .2 * g + f * (low ? .3 : .03), low ? .76 : .8); set(27 + i, s * .2 * g + f * (low ? .28 : 0), .98); }
      else for (const [i, s] of [[0, -1], [1, 1]]) { set(11 + i, s * .28, .36); set(13 + i, s * .42, .55); set(15 + i, s * .2, .66); set(23 + i, s * .17, .72); set(25 + i, s * .2, tall ? .86 : .8); set(27 + i, s * .2, .98); } }
    const K5 = !k.joints && k.back, away = k.act?.faces === 'away' && (!k.joints || played);
    if (K5) { const [hx, hy, nx, ny, lean] = K5, dy = ny + .05 * (B[3] - B[1]) - (j[11][1] + j[12][1]) / 2, cx = (B[0] + B[2]) / 2; j = j.map(q => [q[0] - cx + nx + lean * (q[1] + dy - ny), q[1] + dy, q[2]]); j[7] = j[8] = [hx, hy, 1]; j[0] = [hx, hy, 1]; }   // bend it to the line of the real back
    const p = i => this.at(j[i]).setZ(z), mid = (a, b) => p(a).add(p(b)).multiplyScalar(.5), S = mid(11, 12), Q = mid(23, 24), size = clamp(played ? k.size * H : k.joints ? Math.max(F.torso(t), legless ? 0 : (B[3] - B[1]) * H * .27) : legless ? whole * .27 : Math.max(S.distanceTo(Q), (B[3] - B[1]) * H * .27), .5, 4.2), up = S.clone().sub(Q).normalize(); if (!(up.length() > .5) || (up.y < .3 && !played)) up.set(0, 1, 0); if (legless && k.joints) { if (!F.hips) up.set(clamp(up.x, -.25, .25), 1, 0).normalize(); Q.copy(S).addScaledVector(up, -size); }
    const skull = mid(7, 8).sub(S), nod = (k.joints || K5) && skull.length() > size * .12 ? skull.setZ(0).normalize() : up.clone(); if (nod.y < .45) nod.set(Math.sign(nod.x) * .89, .45, 0).normalize();   // from the shoulders to where the head really is
    const turned = { left: -.7, right: .7, away: Math.PI }[k.act?.faces] ?? 0, spin = k.joints && !played ? 0 : turned;
    const hs = size * .46, R = size * .15, wide = clamp(p(11).distanceTo(p(12)), size * .62, size * .95);
    this.torso.position.copy(S).add(Q).multiplyScalar(.5); this.torso.quaternion.setFromUnitVectors(V(0, 1, 0), up); this.torso.scale.set(wide * .62, Math.max(size, S.distanceTo(Q)) * .62, size * .36); if (this.suit) { const long = S.distanceTo(Q); this.torso.visible = false; this.suit.position.copy(S).addScaledVector(up, long * .16); this.suit.quaternion.copy(this.torso.quaternion).multiply(new THREE.Quaternion().setFromAxisAngle(V(0, 1, 0), spin)); this.suit.scale.set(wide * .3, Math.max(size, long) * .26, size * .27); }
    this.hips.position.copy(Q); this.hips.scale.set(wide * .5, size * .24, size * .32);
    const ear = (j[7][0] + j[8][0]) / 2, turn = { left: -1.1, right: 1.1, viewer: 0, away: 2.7 }[k.act?.faces], yaw = k.head ? k.head.yaw * Math.PI / 120 : turn === 2.7 || (turn !== undefined && (!k.joints || played)) ? turn : clamp((j[0][0] - ear) * this.W / hs * 1.5, -1.25, 1.25), C = S.clone().addScaledVector(nod, hs * T.h * 1.02 + R * .4); C.z = z + .5; this.g.position.y = Math.min(0, H / 2 - .15 - C.y - T.h * hs * 1.12); T.head.position.copy(C); T.head.scale.setScalar(hs);
    const tip = clamp(((j[7][1] + j[8][1]) / 2 - j[0][1]) * H / hs * -.8 , -.5, .95); T.head.rotation.set(played ? 0 : k.head ? k.head.pitch * Math.PI / 180 * 1.3 : finite(tip, 0) * .8, finite(yaw, 0), clamp(-nod.x, -.6, .6) * .7 + sway, 'YXZ'); T.pose({ smile: .25, lidL: 1, lidR: 1, ...(k.kit ? acted(k.kit, (k.head?.pitch ?? 0) * Math.PI / 120) : {}) });
    stretch(this.neck, S, C, R * 1.1);
    this.limbs.forEach((L, i) => { const side = Math.sign(p(11 + i).x - p(12 - i).x) || (i ? 1 : -1), sh = S.clone().add(V(side * wide * .52, -R * .4, .1)), e = p(13 + i).setZ(z + (away ? -.3 : .4)), w = p(15 + i).setZ(z + (away ? -1.2 : .8)), hip = Q.clone().add(V(side * wide * .25, 0, 0)), kn = legless ? hip.clone().add(V(side * size * .06, -size * .95, .5)) : p(25 + i).setZ(z + .5), an = legless ? hip.clone().add(V(side * size * .06, -size * 1.9, .3)) : p(27 + i).setZ(z + .3);
      stretch(L.ua, sh, e, R); stretch(L.fa, e, w, R * .85); L.hand.position.copy(w); L.hand.scale.setScalar(R * 1.15); stretch(L.th, hip, kn, R * 1.15); stretch(L.sh, kn, an, R * .95); L.foot.position.copy(an).add(V(side * R * .3, -R * .5, R)); L.foot.scale.set(R * 1.1, R * .75, R * 1.7); });
  }
}

// moving stuff the idea of the scene needs. Everything follows from t alone, so any frame can be drawn on its own.
const rnd = n => { const v = Math.sin(n * 127.1 + 11.7) * 43758.5453; return v - Math.floor(v); };
class Effect {
  constructor(e, W, actors) {
    this.e = e; this.W = W; this.g = new THREE.Group(); this.bits = []; const wide = e.kind === 'rain' || e.kind === 'snow'; this.x = (e.x - .5) * W; this.top = (.5 - e.top) * H; this.low = (.5 - e.bottom) * H; this.w = Math.max(e.width * W, .5); this.z = 0;
    if (!wide) {   // it falls on, or rises from, whoever is standing there
      const at = a => { const k = a.d.keys[a.d.keys.length >> 1]; return ((k.box[0] + k.box[2]) / 2 - .5) * W; }, near = [...actors].sort((a, b) => Math.abs(at(a) - this.x) - Math.abs(at(b) - this.x))[0];
      if (near && Math.abs(at(near) - this.x) < .12 * W) { this.who = near; if (e.kind === 'water') { const k = near.d.keys[near.d.keys.length >> 1]; this.x = at(near); this.w = Math.max(this.w, (k.box[2] - k.box[0]) * W * .8); this.low = Math.min(this.low, (.5 - k.box[3]) * H); } } }
    const ink = { water: 0x9fdcff, rain: 0xb9d9f2, snow: 0xffffff, smoke: 0x77777c, steam: 0xf4f8fb, fire: 0xff8a1f }[e.kind], n = { water: 70, rain: 110, snow: 80, smoke: 14, steam: 14, fire: 26 }[e.kind];
    for (let i = 0; i < n; i++) { const m = new THREE.Mesh(new THREE.SphereGeometry(1, 12, 10), new THREE.MeshBasicMaterial({ color: e.kind === 'fire' && i % 3 === 0 ? 0xffd84a : e.kind === 'water' && i % 3 === 0 ? 0xe9f8ff : ink, transparent: true, opacity: .8, depthWrite: false })); this.g.add(m); this.bits.push(m); }
  }
  draw(t) {
    const { kind } = this.e, H0 = this.top - this.low, z0 = this.who?.wide ? (sample(this.who.d.keys, t)?.z ?? this.who.z) : 0;
    this.bits.forEach((m, i) => { const a = rnd(i), b = rnd(i + 500), c = rnd(i + 900), f = v => (v % 1 + 1) % 1; let x, y, s;
      if (kind === 'water') { if (i < 54) { const p = f(a + t * (1.3 + .5 * b)); x = this.x + (c - .5) * this.w * (.45 + .55 * p); y = this.top - p * H0; s = [.045, .3 + .15 * b, .045]; }
        else { const p = f(a + t * 2.2); x = this.x + (c - .5) * this.w * (1 + p); y = this.low + .15 + Math.sin(p * Math.PI) * .55; s = [.08, .08, .08]; } m.material.opacity = .8; }   // the stream, then the splashes at its foot
      else if (kind === 'rain') { const p = f(a + t * (1.2 + .5 * b)); x = (c - .5) * this.W * 1.1 - p * .6; y = H / 2 - p * H; s = [.03, .32, .03]; m.material.opacity = .6; }
      else if (kind === 'snow') { const p = f(a + t * (.1 + .08 * b)); x = (c - .5) * this.W * 1.1 + Math.sin(t + i) * .3; y = H / 2 + .3 - p * (H + .6); s = Array(3).fill(.06 + .07 * b); m.material.opacity = .95; }
      else if (kind === 'fire') { const p = f(a + t * (.9 + .6 * b)); x = this.x + (c - .5) * this.w * (1 - .7 * p); y = this.low + p * H0; const r = (.12 + .16 * this.w) * (1 - .8 * p); s = [r, r * 1.5, r]; m.material.opacity = .9 * (1 - p * .6); }
      else { const p = f(i / this.bits.length + t * .16); x = this.x + (c - .5) * this.w * (.5 + p) + Math.sin(t * .8 + i) * .2 * p; y = this.low + p * H0; const r = (.25 + .25 * this.w) * (.35 + p); s = [r, r, r]; m.material.opacity = (kind === 'steam' ? .35 : .5) * Math.sin(Math.PI * p); }
      m.position.set(x, y, z0 + (kind === 'water' && i % 4 === 0 ? -1.4 : 2.6)); m.scale.set(...s); });
  }
}

class Thing {   // the one object the idea turns on; always in front, so it cannot be missed
  constructor(d, W) { this.d = d; this.W = W; this.g = new THREE.Group(); const s = Math.max(d.size * H * 1.25, .9), m = K.cloth(color(d.color, 0xcc8844)), r = s / 2;   // a little bigger than life
    const shape = { ball: () => K.blob(r, r, r, m), box: () => K.roundBox(s, s * .7, s * .3, s * .08, m), stick: () => K.capsule([-r, -r * .4, 0], [r, r * .4, 0], s * .07, s * .07, m), disc: () => K.blob(r, r, s * .1, m),
      bottle: () => K.lathe([[0, -r], [s * .16, -r], [s * .17, r * .2], [s * .06, r * .55], [s * .06, r], [0, r]], m) }[d.shape] ?? (() => K.blob(r, r, r, m)); this.g.add(shape()); }
  draw(t) { const ks = this.d.keys; let i = 0; while (i + 1 < ks.length && ks[i + 1].t <= t) i++; const a = ks[i], b = ks[i + 1], w = b && t > a.t ? (t - a.t) / (b.t - a.t) : 0, e = w * w * (3 - 2 * w), x = b ? mix(a.x, b.x, e) : a.x, y = b ? mix(a.y, b.y, e) : a.y;
    this.g.position.set((x - .5) * this.W, (.5 - y) * H, 14); this.g.rotation.z = Math.sin(t * 2.3) * .12; }
}

async function design(kind, name, extra) {
  try { const mod = await import(`./${kind}/${name}.js`); if (kind === 'cast') { const T = new Toy(); mod.default(T); return T.finish(); } const S = new Place(extra); mod.default(S); return S.finish(); }
  catch (e) { (window.__faults ??= []).push(`${kind}/${name}: ${e.message}`); if (kind === 'cast') return plainToy({}); const S = new Place(extra); S.sky(0x8fbbe0, 0xdfeaf2); return S.finish(); }
}
const size = () => { const W = H * innerWidth / innerHeight; renderer.setPixelRatio(1); renderer.setSize(innerWidth, innerHeight, false); Object.assign(camera, { left: -W / 2, right: W / 2 }); camera.updateProjectionMatrix(); return W; };

async function part(kind, name) {   // ?part=cast/A or ?part=sets/S1: test one design on its own
  const W = size(); let faults = [];
  try {
    const mod = await import(`./${kind}/${name}.js`);
    if (kind === 'cast') { const T = new Toy(); mod.default(T); T.finish(); faults = T.faults(); const show = (x, yaw, p) => { const U = new Toy(); mod.default(U); U.finish(); U.pose(p); const g = new THREE.Group(); U.head.rotation.y = yaw; U.body.position.set(0, -U.h * .98, -1.2); const n = K.capsule([0, -U.h - .5, -.9], [0, -.5, -.2], .4, .4, U.skinMat); g.add(U.head, U.body, n); U.prop.position.set(1.7, -1.4, 1.5); g.add(U.prop); g.position.set(x, .9, 0); g.scale.setScalar(1.75); scene.add(g); }; show(-W * .25, 0, {}); show(W * .25, .6, { smile: .9, open: .3 }); }
    else { const S = new Place(W); mod.default(S); S.finish(); scene.add(S.group, S.near); let n = 0; scene.traverse(o => n += !!o.isMesh); if (n < 4) faults.push('the set has almost nothing in it'); }
    const bad = []; scene.traverse(o => { if (o.isMesh && o.geometry.attributes.position.array.some?.(v => !Number.isFinite(v))) bad.push(1); }); if (bad.length) faults.push('some shapes have NaN coordinates: check the arguments you pass');
    renderer.render(scene, camera); window.__result = { ok: true, faults };
  } catch (e) { window.__result = { ok: false, faults: [`${e.name}: ${e.message}`], stack: String(e.stack).split('\n').slice(0, 3).join(' | ') }; }
}

async function movie() {
  const { movie: M } = await import('./movie.js'); let W = size(), W0 = H * M.width / M.height; const shots = [];
  for (const s of M.shots) {
    const g = new THREE.Group(), S = await design('sets', s.set, W0); S.group.scale.setScalar(1.05); g.add(S.group); const near = S.before(s.front); if (near) g.add(near); const actors = [];
    for (const [i, p] of s.people.entries()) { const T = p.who ? await design('cast', p.who) : plainToy(p.plain); const a = new Actor(T, p, s.wide, W0, s.wide ? i * 1.6 - 1 : i * 3); g.add(a.g); actors.push(a); }
    const effects = (s.effects ?? []).map(e => { const f = new Effect(e, W0, actors); g.add(f.g); return f; });
    g.visible = false; scene.add(g); if (s.thing) { const o = new Thing(s.thing, W0); g.add(o.g); effects.push(o); }
    shots.push({ ...s, g, actors, S, effects, near });
  }
  let playing = !query.has('still'), t0 = performance.now(); const sound = new Audio('./sound.m4a'); sound.loop = true;
  const draw = t => { t = ((t % M.duration) + M.duration) % M.duration; let now = shots[0]; for (const s of shots) { s.g.visible = false; if (t >= s.start - 1e-6) now = s; } now.g.visible = true; const c = now.camera?.length ? sample(now.camera, t) : null; now.S.group.position.set(clamp(c?.x ?? 0, -.05, .05) * W0, clamp(c?.y ?? 0, -.05, .05) * H, 0); now.near?.position.copy(now.S.group.position); for (const a of now.actors) a.draw(t); for (const e of now.effects) e.draw(t); renderer.render(scene, camera); };
  addEventListener('resize', () => { W = size(); draw(0); }); addEventListener('click', () => { sound.currentTime = 0; sound.play().catch(() => {}); t0 = performance.now(); playing = true; });
  window.__loop = { duration: M.duration, faults: window.__faults ?? [], seek(t) { playing = false; draw(t); } }; draw(0);
  (function tick(n) { if (playing) draw((n - t0) / 1000); requestAnimationFrame(tick); })(t0);
}
if (query.has('part')) part(...query.get('part').split('/')); else movie().catch(e => { window.__error = String(e.stack ?? e); });
