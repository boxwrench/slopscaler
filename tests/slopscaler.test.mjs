import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createPlayer, loadScene } from '../slopscaler.js';

function close(a, b) {
  if (typeof a === 'number' && typeof b === 'number') {
    assert.ok(Math.abs(a - b) < 1e-8, `${a} != ${b}`);
  } else if (a && b && typeof a === 'object' && typeof b === 'object') {
    assert.deepEqual(Object.keys(a), Object.keys(b));
    for (const key of Object.keys(a)) close(a[key], b[key]);
  } else {
    assert.deepEqual(a, b);
  }
}

const data = (yaw, lid, x) => ({
  face: { head: { yaw, pitch: 0, roll: 0 }, kit: { lidL: lid, look: [x, 0] } },
  pose: { joints: [[x, 0, 1]] },
});
const fixture = {
  version: 1, clip: { duration: 2 }, people: { p1: {} },
  frames: [
    { t: 0, shot: 0, people: { p1: data(170, 1, 0) } },
    { t: .2, shot: 0, people: { p1: data(-170, 0, .4) } },
    { t: .7, shot: 1, people: { p1: data(0, 1, .8) } },
    { t: 1.1, shot: 1, people: { p1: null } },
    { t: 1.6, shot: 1, people: { p1: data(30, .2, .6) } },
  ],
};
const player = await loadScene(`data:application/json,${encodeURIComponent(JSON.stringify(fixture))}`);
close(player.faceAt(.1), { lidL: .5, look: [.2, 0] });
close(player.headAt(.1).yaw, Math.PI);
close(player.poseAt(.1), [[.2, 0, 1]]);
close(player.faceAt(.4), fixture.frames[1].people.p1.face.kit);
close(player.faceAt(.9), fixture.frames[2].people.p1.face.kit);
close(player.faceAt(1.1), null);
close(player.poseAt(1.4), null);
close(player.headAt(.2, 'missing'), null);
close(player.headAt(2), player.headAt(0));
close(player.poseAt(-.1), player.poseAt(1.9));
close(createPlayer(fixture, { loop: false }).headAt(10), player.headAt(1.9));
assert.throws(() => player.poseAt(NaN));
close(player.cameraAt(.1), null);
const cameraScene = {
  ...fixture, version: 2, clip: { ...fixture.clip, width: 200, height: 100 },
  frames: fixture.frames.map((frame, i) => ({
    ...frame,
    camera: [
      { pan_x: 0, pan_y: 0, zoom: 1, roll: 170 },
      { pan_x: 20, pan_y: 10, zoom: 2, roll: -170 },
      { pan_x: 0, pan_y: 0, zoom: 1, roll: 0 },
      null,
      { pan_x: -20, pan_y: -10, zoom: .5, roll: 30 },
    ][i],
  })),
};
const cameraPlayer = createPlayer(cameraScene);
close(cameraPlayer.cameraAt(.1), { offset: { x: -.05, y: .05 }, fovScale: 2 / 3, roll: Math.PI });
close(cameraPlayer.cameraAt(.5), cameraPlayer.cameraAt(.2));
close(cameraPlayer.cameraAt(.7), { offset: { x: 0, y: 0 }, fovScale: 1, roll: 0 });
close(cameraPlayer.cameraAt(.9), cameraPlayer.cameraAt(.7));
close(cameraPlayer.cameraAt(1.1), null);
close(cameraPlayer.cameraAt(-.1), cameraPlayer.cameraAt(1.6));
close(cameraPlayer.cameraAt(2), cameraPlayer.cameraAt(0));
close(createPlayer(cameraScene, { loop: false }).cameraAt(10), cameraPlayer.cameraAt(1.6));
assert.throws(() => cameraPlayer.cameraAt(Infinity));
const detached = structuredClone(cameraScene);
detached.frames[1].camera.anchored = false;
close(createPlayer(detached).cameraAt(.1), cameraPlayer.cameraAt(0));
close(createPlayer(detached).cameraAt(.2), null);
console.log('cameraAt passed: v1 compatibility, offsets, zoom, roll, cuts, gaps, and looping');
console.log('Fixture passed: load, irregular timing, interpolation, angular wrap, cuts, gaps, and looping');

for (const file of process.argv.slice(2)) {
  const scene = JSON.parse(await readFile(file, 'utf8'));
  const playback = createPlayer(scene);
  const people = Object.keys(scene.people);
  let midpoints = 0;
  for (const [i, frame] of scene.frames.entries()) {
    const next = scene.frames[i + 1];
    const camera = frame.camera;
    close(playback.cameraAt(frame.t), camera && camera.anchored !== false ? {
      offset: { x: -camera.pan_x / scene.clip.width, y: camera.pan_y / scene.clip.height },
      fovScale: 1 / camera.zoom, roll: camera.roll * Math.PI / 180,
    } : null);
    for (const person of people) {
      const sample = frame.people[person];
      const face = sample?.face;
      close(playback.faceAt(frame.t, person), face?.kit ?? null);
      close(playback.headAt(frame.t, person), face ? Object.fromEntries(
        Object.entries(face.head).map(([axis, value]) => [axis, value * Math.PI / 180])) : null);
      close(playback.poseAt(frame.t, person), sample?.pose?.joints ?? null);
      const nextFace = next?.people[person]?.face;
      if (face && nextFace && frame.shot === next.shot) {
        const t = (frame.t + next.t) / 2;
        close(playback.faceAt(t, person).open, (face.kit.open + nextFace.kit.open) / 2);
        midpoints++;
      }
    }
  }
  console.log(`${scene.clip.file}: ${scene.frames.length} frame times × ${people.length} IDs, ${midpoints} measured midpoints passed`);
}
