# Scene format · version 2

All times are seconds from the first presented frame. All image coordinates use top-left origin, +X right and +Y down. X and Y are divided by image width and height, respectively.

| Field | Shape and meaning |
|---|---|
| `version` | Integer schema version, currently 2 |
| `clip` | `file` basename, `width`, `height` in pixels, `frame_count`, `duration`, `fps` as frame count divided by duration |
| `shots[]` | Zero-based `id`, inclusive `start_frame`, exclusive `end_frame`, inclusive `start`, exclusive `end` and `transition` of `start`, `hard cut`, or `punch-in/out` |
| `people` | Map from track ID, e.g. `p1`, to inclusive `first_frame` and `last_frame` |
| `frames[]` | One record per source frame with presentation start `t`, display duration `dt`, `shot` ID and a `people` map |
| `frames[].people[id]` | `null` for a gap, or a visible observation with nullable `pose` and `face`. `box` is normalized `[left,top,right,bottom]`, `box_source` is `detector`, `pose` or `face`, and `score` is the detector confidence or `null`. |
| `pose` | `joints` contains 33 triples `[x,y,visibility]` in MediaPipe Pose order. `box` is `[left,top,right,bottom]` over joints with visibility ≥0.5, clipped to the image. Raw joint coordinates can extend outside the image. |
| `face` | `box` over the face landmarks, clipped to the image. `head` contains `yaw`, `pitch`, `roll` in degrees. `blendshapes` maps all 52 original MediaPipe category names to scores. `gaze` contains anatomical `left` and `right` eye directions as normalized local `[x,y]` values. `kit` is the mapped face object. |

GIF delays come from each composited frame, with a 100 ms fallback for missing or zero delays. Video timing uses best-effort presentation timestamps and the last frame's duration if available. Frames persist for their own `dt`, including the final frame. Up to two faces and two poses are measured per frame. Person boxes can support additional tracks and can keep an ID visible during landmark dropouts. A gap has no predicted box or fabricated landmarks. ID assignment uses geometry, recent velocity and torso color when usable, and can resume after a short gap. Under dark or monochromatic lighting, box-only associations use tighter spatial gates. Brief, weakly supported tracks are omitted. IDs can split when appearance or position changes considerably.

## Camera, depth and objects

| Field | Shape and meaning |
|---|---|
| `frames[].camera` | `null` for an unsolved frame, otherwise `pan_x` and `pan_y` in source pixels (background displacement at image center), `zoom` as linear magnification, `roll` in positive-clockwise degrees, `shake` in source pixels or `null`, background feature `inliers` and boolean `anchored`. Each shot starts with identity and zero inliers. Shake is half the difference between adjacent motion increments at the image center. If an intervening displacement could not be recovered, accumulation resumes from the last estimate with `anchored: false`. |
| `shots[].camera_summary` | Short motion cue or `null`. |
| `shots[].cut_evidence` | Source of the boundary decision. Values are `start`, `frame difference`, `background zoom jump` or `subject reframe with weak background`. The last case flags a likely framing discontinuity from subject size and frame appearance with insufficient background features for a zoom measurement. |
| `frames[].objects` | Per-frame non-person COCO detections with `label`, confidence `score` and normalized `box`. |
| `shots[].objects` | Persistent instances with `label`, highest-scoring observed `box`, inclusive `first_frame` and `last_frame`, display-time `coverage` and `median_score`. Promotion requires at least two detections, 40% shot coverage and median score ≥0.55. |
| `shots[].depth_preview` | Filename relative to the output directory. |
| `shots[].depth_samples` | Up to seven samples per shot. Each has a source `frame` and `t`, `people`, `near_to_far` IDs, `background_near` or `null`, and `ground_candidate` or `null`. Preview brightness increases toward the camera. |
| `depth_samples[].people[id]` | `near` is the median local inverse depth from the `region` (`torso`, `box` or `face`). `background_delta` subtracts the median outside the person masks and is nullable. `hands` contains measurements only for visible anatomical `left` or `right` hands with enough landmarks. Each gives `torso_delta` and `relation` (`in_front`, `behind` or `unclear`). |
| `ground_candidate` | A lower-image inverse-depth plane near visible feet with slopes `across_image` and `down_image` per normalized image axis, plus fit `agreement` (R²). Verify the surface in the preview. |

Depth is relative within a single frame. The map is normalized by the sample's 5th–95th percentile span, so a positive delta indicates a nearer patch. Small deltas (within ±0.07 for hands) are uncertain. Missing hands or a missing floor candidate indicate insufficient evidence. Ground gradients describe depth across the image, with no calibrated angle to horizontal.

## Head and gaze

The head angles come from the rotation component of the facial transformation matrix. Place the rig facing local +Z, with the camera on the +Z side, world +Y up and +X toward screen-right. Use a three.js Euler with order `YXZ`, X = pitch, Y = yaw and Z = roll.

| Positive value | Camera view |
|---|---|
| Yaw | Nose turns toward screen-right |
| Pitch | Nose tilts down |
| Roll | Counterclockwise rotation |
| Gaze X / Y | Toward the face's local right / up |
| Asymmetry | Mouth corner on local +X rises relative to the other |

The overlay's red, green and blue arrows are the matrix's projected local X, Y and Z axes. Numeric head labels and curves use the filtered angles. Horizontal reflection should negate yaw, roll, gaze X and mouth asymmetry, and preserve pitch. Individual model estimates vary under reflection.

## Kit face

Kit `L` means the local −X side (screen-left when front-facing), corresponding to the subject's anatomical right.

| Channels | Range and meaning |
|---|---|
| `lidL`, `lidR` | 0 closed to 1 open, using blink, wide and squint scores |
| `lowL`, `lowR` | 0 relaxed to 1 raised lower lid |
| `look` | `[x,y]` in −1…1, averaging the estimated directions of the two eyes |
| `browL`, `browR` | −1 lowered to 1 raised |
| `browTilt` | −1 outer ends higher to 1 inner ends higher, following the mesh displacement in `kit.js` |
| `smile` | −1 frown to 1 smile |
| `asym` | −1 to 1, signed relative mouth-corner lift |
| `press`, `open` | 0…1 lip compression and jaw opening |
| `mouthW` | Width multiplier, bounded to 0.55…1.45, neutral at 1 |

These mappings are rig controls. Gaze is a blendshape-based direction estimate. Head and kit values use a light time-based filter that weakens on large changes and resets on a missing frame or a cut. Blendshapes, per-eye gaze and pose landmarks are per-frame estimates.

## JavaScript

`loadScene(url, options)` fetches the JSON. `createPlayer(scene, options)` accepts an already parsed object. Both expose `duration`, `faceAt(t, id)`, `headAt(t, id)`, `poseAt(t, id)` and `cameraAt(t)`. The default ID is the first listed track. Face values are ready for `G.set`, head angles are in radians and pose values are the 33 normalized joint triples. Each sampler returns `null` for a missing measurement. The player accepts version 1 scenes, which yield `null` from `cameraAt`.

`cameraAt(t)` returns `{offset: {x, y}, fovScale, roll}` for samples with a shot-relative anchor. Offset is camera-local X right and Y up in fractions of the visible width and height. It negates the background slide in X and converts the image Y convention. `fovScale = 1 / zoom` scales the tangent of the baseline half FOV. Apply `roll` in radians around the camera's local +Z axis to produce the measured background rotation. A zoom cue estimated from subject scale can extend beyond the end of the measured camera path.

Within a shot, adjacent measured samples interpolate linearly, with shortest-path angle interpolation. Before a cut or a missing sample, a measured frame holds for its own display interval. During a missing frame the sampler returns `null`. The final frame holds until the end. Playback wraps by default, including negative time. `{loop: false}` clamps to the clip endpoints.
