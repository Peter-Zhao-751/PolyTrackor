/**
 * build_parttypes.mjs — extract part-type collision meshes + detectors from PolyTrack GLBs.
 *
 * Reads:  assets/game/0.6.2/models/{road,road_wide,planes,blocks,pillar,signs,wall_track,car}.glb
 * Writes: assets/game/0.6.2/parttypes.json
 *
 * Ported from main.bundle.js module 2600 (part config list `yD`) and the TrackPartManager
 * `init()` mesh-loading logic (module ~6485).
 *
 * Usage:  node extractor/build_parttypes.mjs
 */

import { createRequire } from 'module';
import { readFileSync, writeFileSync, mkdirSync } from 'fs';
import { dirname, resolve } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(__dirname, '..');
const assetDir = resolve(repoRoot, 'assets/game/0.6.2/models');
const outPath  = resolve(repoRoot, 'assets/game/0.6.2/parttypes.json');

// ── GLB loader (gltf-transform + draco3d) ─────────────────────────────────────
const require = createRequire(import.meta.url);

import { NodeIO } from '@gltf-transform/core';
import { KHRDracoMeshCompression } from '@gltf-transform/extensions';
const draco3d = require('draco3d');

const io = new NodeIO();
io.registerExtensions([KHRDracoMeshCompression]);
const decoderModule = await draco3d.createDecoderModule({});
io.registerDependencies({ 'draco3d.decoder': decoderModule });

// ── Scene map: scene-name -> GLB filename ─────────────────────────────────────
const SCENE_FILES = {
  'Road':      'road.glb',
  'RoadWide':  'road_wide.glb',
  'Planes':    'planes.glb',
  'Blocks':    'blocks.glb',
  'Pillar':    'pillar.glb',
  'Signs':     'signs.glb',
  'WallTrack': 'wall_track.glb',
};

// ── Load all GLB documents ────────────────────────────────────────────────────
console.error('Loading GLB files...');
const docs = {};      // sceneName -> gltf-transform Document
const nodeMap = {};   // sceneName -> Map<nodeName, Node>

for (const [name, file] of Object.entries(SCENE_FILES)) {
  const path = resolve(assetDir, file);
  console.error(`  ${name} <- ${file}`);
  const doc = await io.read(path);
  docs[name] = doc;
  // Build a node-name -> Node map (Three.js getObjectByName resolves node names)
  const nm = new Map();
  for (const node of doc.getRoot().listNodes()) {
    if (node.getName()) nm.set(node.getName(), node);
  }
  nodeMap[name] = nm;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

/**
 * Extract a flat Float32Array of position vertices from a gltf-transform document
 * for the named node, applying the transform options from main.bundle.js.
 *
 * The game uses Three.js's `scene.getObjectByName(nodeName)` which resolves
 * against node names (not mesh names).  Each node may be a leaf mesh or a
 * group with children; we collect positions from all primitives below it.
 *
 * Options (from the third element of each model tuple in yD):
 *   flipX, flipY, flipZ    — mirror the mesh on that axis
 *   offset: [x,y,z]        — translate (applied AFTER any flipY-induced offset)
 *   scale: [x,y,z]         — scale before flip
 *   quaternion: [x,y,z,w]  — rotate before flip
 *
 * The game code merges all sub-meshes via mergeGeometries, applies transforms,
 * and reads physicsShapeVertices from the result.  We replicate that here.
 *
 * Note: gltf-transform nodes also carry their own local transform (translation,
 * rotation, scale) but in practice PolyTrack's GLBs store geometry in world
 * space already (the game calls applyMatrix4(mesh.matrix) and
 * updateMatrixWorld() so node transforms are baked).  We honour that by reading
 * the raw position array (which is already in local/world coords as exported).
 */
function extractMeshVertices(sceneName, nodeName, options = {}) {
  const nm = nodeMap[sceneName];
  if (!nm) throw new Error(`Scene not found: ${sceneName}`);

  // Three.js getObjectByName searches the scene graph recursively.
  // gltf-transform's nodeMap is flat but covers all descendants.
  const targetNode = nm.get(nodeName);
  if (!targetNode) {
    throw new Error(`Mesh "${nodeName}" not found in scene "${sceneName}"`);
  }

  // Collect position vertices from the node's mesh (if leaf) or from all
  // descendant nodes that have meshes (if group).
  //
  // IMPORTANT: replicate Three.js .toNonIndexed() — the real game calls
  // geometry.toNonIndexed() before reading position.array, so we must
  // expand indexed geometry (N unique verts + M indices → M verts, one per
  // index).  The physics engine (addTrackPartConfiguration) receives the
  // expanded vertex count and fails with a WASM exception if given the compact
  // indexed form.
  //
  // CRITICAL: replicate Three.js updateMatrixWorld(true) + applyMatrix4(node.matrix).
  // The game bakes the node's local transform (translation/rotation/scale) into the
  // geometry before merging.  We must do the same — many GLB nodes are offset from
  // the canonical unit cell (e.g. Road/Straight has translation (0,0,11) so its
  // raw vertices go from z=-21…-1 but the physics engine expects z=-10…+10).
  //
  // We compute a 4×4 column-major matrix from each node's translation/rotation/scale
  // and apply it to all vertices collected from that node.

  /** Apply a TRS node transform to raw position array elements, in-place. */
  function applyNodeTransform(node, positions, startIdx) {
    const [tx, ty, tz] = node.getTranslation();
    const [rx, ry, rz, rw] = node.getRotation();
    const [sx, sy, sz] = node.getScale();

    // Skip identity transforms (very common — most nodes are at origin with no rot/scale)
    const hasT = tx !== 0 || ty !== 0 || tz !== 0;
    const hasR = rx !== 0 || ry !== 0 || rz !== 0 || rw !== 1;
    const hasS = sx !== 1 || sy !== 1 || sz !== 1;
    if (!hasT && !hasR && !hasS) return;

    for (let i = startIdx; i < positions.length; i += 3) {
      let x = positions[i], y = positions[i + 1], z = positions[i + 2];

      // 1. Scale
      if (hasS) { x *= sx; y *= sy; z *= sz; }

      // 2. Quaternion rotation (applyQuaternion, same formula as Three.js)
      if (hasR) {
        const lv = 2 * (ry * z - rz * y);
        const hv = 2 * (rz * x - rx * z);
        const cv = 2 * (rx * y - ry * x);
        x = x + rw * lv + ry * cv - rz * hv;
        y = y + rw * hv + rz * lv - rx * cv;
        z = z + rw * cv + rx * hv - ry * lv;
      }

      // 3. Translation
      if (hasT) { x += tx; y += ty; z += tz; }

      positions[i] = x; positions[i + 1] = y; positions[i + 2] = z;
    }
  }

  function collectPositions(node, out) {
    const mesh = node.getMesh();
    if (mesh) {
      const startIdx = out.length;
      for (const prim of mesh.listPrimitives()) {
        const posAccessor = prim.getAttribute('POSITION');
        if (!posAccessor) continue;
        const pos = posAccessor.getArray();
        if (!pos) continue;
        const idxAccessor = prim.getIndices();
        if (idxAccessor) {
          // Expand: for each index, emit the corresponding vertex (toNonIndexed)
          const idx = idxAccessor.getArray();
          for (let i = 0; i < idx.length; i++) {
            const vi = idx[i] * 3;
            out.push(pos[vi], pos[vi + 1], pos[vi + 2]);
          }
        } else {
          // Already non-indexed: emit all vertices as-is
          for (let i = 0; i < pos.length; i++) out.push(pos[i]);
        }
      }
      // Bake this node's TRS into the vertices we just emitted
      applyNodeTransform(node, out, startIdx);
    }
    for (const child of node.listChildren()) collectPositions(child, out);
  }

  const allPositions = [];
  collectPositions(targetNode, allPositions);

  if (allPositions.length === 0) {
    throw new Error(`Node "${nodeName}" in "${sceneName}" has no position data`);
  }

  // Apply transforms (replicate the game's geometry manipulation)
  let verts = new Float32Array(allPositions);
  const { flipX = false, flipY = false, flipZ = false,
          offset = null, scale = null, quaternion = null } = options;

  // 1. Scale
  if (scale) {
    for (let i = 0; i < verts.length; i += 3) {
      verts[i]   *= scale[0];
      verts[i+1] *= scale[1];
      verts[i+2] *= scale[2];
    }
  }

  // 2. Quaternion rotation
  if (quaternion) {
    const [qx, qy, qz, qw] = quaternion;
    for (let i = 0; i < verts.length; i += 3) {
      const x = verts[i], y = verts[i+1], z = verts[i+2];
      // q * v * q^{-1}
      const ix = qw*x + qy*z - qz*y;
      const iy = qw*y + qz*x - qx*z;
      const iz = qw*z + qx*y - qy*x;
      const iw = -qx*x - qy*y - qz*z;
      verts[i]   = ix*qw + iw*(-qx) + iy*(-qz) - iz*(-qy);
      verts[i+1] = iy*qw + iw*(-qy) + iz*(-qx) - ix*(-qz);
      verts[i+2] = iz*qw + iw*(-qz) + ix*(-qy) - iy*(-qx);
    }
  }

  // 3. Find the max Y if flipY (needed for flipY offset, which the game applies BEFORE offset)
  let maxY = -Infinity;
  if (flipY) {
    for (let i = 1; i < verts.length; i += 3) maxY = Math.max(maxY, verts[i]);
  }

  // 4. Flip axes (scale by -1 on the flipped axis)
  if (flipX) for (let i = 0; i < verts.length; i += 3) verts[i]     *= -1;
  if (flipY) for (let i = 1; i < verts.length; i += 3) verts[i]     *= -1;
  if (flipZ) for (let i = 2; i < verts.length; i += 3) verts[i]     *= -1;

  // 5. Offset — game uses: if flipY, translate(s.x, s.y + maxY, s.z), else translate(s.x, s.y, s.z)
  //    Also: if no explicit offset but flipY, still translate by (0, maxY, 0)
  if (offset) {
    const ox = offset[0];
    const oy = flipY ? offset[1] + maxY : offset[1];
    const oz = offset[2];
    for (let i = 0; i < verts.length; i += 3) {
      verts[i]   += ox;
      verts[i+1] += oy;
      verts[i+2] += oz;
    }
  } else if (flipY) {
    // No explicit offset but flipY still needs the maxY shift
    for (let i = 1; i < verts.length; i += 3) {
      verts[i] += maxY;
    }
  }

  return verts;
}

/**
 * Merge multiple Float32Arrays of vertices (like Three.js mergeGeometries).
 */
function mergeVerts(...arrays) {
  const total = arrays.reduce((s, a) => s + a.length, 0);
  const out = new Float32Array(total);
  let offset = 0;
  for (const a of arrays) {
    out.set(a, offset);
    offset += a.length;
  }
  return out;
}

// ── Part type enum — EXACT values from main.bundle.js module 494 ─────────────
// Extracted verbatim: e[e.Name=N]="Name"
const T = {
  Straight:0, TurnSharp:1, SlopeUp:2, SlopeDown:3, Slope:4,
  Start:5, Finish:6, ToWideMiddle:7, ToWideLeft:8, ToWideRight:9,
  StraightWide:10, InnerCornerWide:11, OuterCornerWide:12,
  SlopeUpLeftWide:13, SlopeUpRightWide:14, SlopeDownLeftWide:15, SlopeDownRightWide:16,
  SlopeLeftWide:17, SlopeRightWide:18, PillarTop:19, PillarMiddle:20,
  PillarBottom:21, PillarShort:22, PlanePillarBottom:23, PlanePillarShort:24,
  Plane:25, PlaneWall:26, PlaneWallCorner:27, PlaneWallInnerCorner:28,
  Block:29, WallTrackTop:30, WallTrackMiddle:31, WallTrackBottom:32,
  PlaneSlopeUp:33, PlaneSlopeDown:34, PlaneSlope:35,
  TurnShort:36, TurnLong:37, SlopeUpLong:38, SlopeDownLong:39,
  TurnSLeft:41, TurnSRight:42, IntersectionT:43, IntersectionCross:44,
  PillarBranch1:45, PillarBranch2:46, PillarBranch3:47, PillarBranch4:48,
  WallTrackBottomCorner:49, WallTrackMiddleCorner:50, WallTrackTopCorner:51,
  Checkpoint:52, HalfBlock:53, QuarterBlock:54, HalfPlane:55,
  QuarterPlane:56, PlaneBridge:57, SignArrowLeft:58, SignArrowRight:59,
  SignArrowUp:61, SignArrowDown:62, SignWarning:63, SignWrongWay:64,
  CheckpointWide:65, WallTrackCeiling:66, WallTrackFloor:67,
  BlockSlopedDown:68, BlockSlopedDownInnerCorner:69, BlockSlopedDownOuterCorner:70,
  BlockSlopedUp:71, BlockSlopedUpInnerCorner:72, BlockSlopedUpOuterCorner:73,
  FinishWide:74, PlaneCheckpoint:75, PlaneFinish:76, PlaneCheckpointWide:77,
  PlaneFinishWide:78, WallTrackBottomInnerCorner:79, WallTrackInnerCorner:80,
  WallTrackTopInnerCorner:81, TurnLong2:82, TurnLong3:83,
  BlockSlopeUp:85, BlockSlopeDown:86, BlockSlopeVerticalTop:87,
  BlockSlopeVerticalBottom:88, PlaneSlopeVerticalBottom:90,
  StartWide:91, PlaneStart:92, PlaneStartWide:93,
  TurnShortLeftWide:94, TurnShortRightWide:95, TurnLongLeftWide:96,
  TurnLongRightWide:97, SlopeUpVertical:98, IntersectionY:99,
  IntersectionYLong:100,
  PillarBranch1Top:101, PillarBranch1Bottom:102, PillarBranch1Middle:103,
  PillarBranch2Top:104, PillarBranch2Middle:105, PillarBranch2Bottom:106,
  PillarBranch3Top:107, PillarBranch3Middle:108, PillarBranch3Bottom:109,
  PillarBranch4Top:110, PillarBranch4Middle:111, PillarBranch4Bottom:112,
  PillarBranch5:113, PillarBranch5Top:114, PillarBranch5Middle:115, PillarBranch5Bottom:116,
  ToWideDouble:117, ToWideDiagonal:118,
  StraightPillarBottom:119, StraightPillarShort:120,
  TurnSharpPillarBottom:121, TurnSharpPillarShort:122,
  IntersectionTPillarBottom:123, IntersectionTPillarShort:124,
  IntersectionCrossPillarBottom:125, IntersectionCrossPillarShort:126,
  PlaneBridgeCorner:127, PlaneBridgeIntersectionT:128, PlaneBridgeIntersectionCross:129,
  BlockBridge:130, BlockBridgeCorner:131, BlockBridgeIntersectionT:132, BlockBridgeIntersectionCross:133,
  WallTrackCeilingCorner:134, WallTrackCeilingPlaneCorner:135,
  WallTrackFloorCorner:136, WallTrackFloorPlaneCorner:137,
  SlopeUpVerticalLeftWide:138, SlopeUpVerticalRightWide:139,
  BlockSlopeVerticalCornerTop:140, BlockSlopeVerticalCornerBottom:141,
  WallTrackSlopeToVertical:142, PlaneSlopeToVertical:143, BlockSlopeToVertical:144,
  PlaneSlopeUpLong:145, PlaneSlopeDownLong:146,
  SlopeUpLongLeftWide:147, SlopeUpLongRightWide:148,
  SlopeDownLongLeftWide:149, SlopeDownLongRightWide:150,
  BlockSlopeUpLong:151, BlockSlopeDownLong:152,
  BlockSlopeVerticalInnerCornerBottom:153, BlockSlopeVerticalInnerCornerTop:154,
  BlockInnerCorner:155, SlopeToVertical:156,
  SlopeToVerticalLeftWide:157, SlopeToVerticalRightWide:158,
  StraightTilted:159, TurnShortTilted:160, TurnLongTilted:161,
  TurnLong2Tilted:162, TurnLong3Tilted:163,
  TurnSLongLeft:164, TurnSLongRight:165,
  ToTiltedLeft:166, ToTiltedRight:167,
  PillarTopSlope:168, PillarShortSlope:169,
  HalfPlaneSlopeBottomLeft:170, HalfPlaneSlopeBottomRight:171,
  HalfPlaneSlopeTopLeft:172, HalfPlaneSlopeTopRight:173,
  HalfBlockSlopeBottomLeft:174, HalfBlockSlopeBottomRight:175,
  HalfBlockSlopeTopLeft:176, HalfBlockSlopeTopRight:177,
  PlaneWallSlopeLeft:178, PlaneWallSlopeRight:179,
  PlaneWallSlopeUpLeft:180, PlaneWallSlopeUpRight:181,
  PlaneWallSlopeDownLeft:182, PlaneWallSlopeDownRight:183,
  PlaneWallSlopeUpLongLeft:184, PlaneWallSlopeUpLongRight:185,
  PlaneWallSlopeDownLongLeft:186, PlaneWallSlopeDownLongRight:187,
  BlockOuterCorner:188,
};

// Detector types (from module 3080)
const DetectorType = { Checkpoint: 0, Finish: 1 };

// ── Part configuration list — ported from main.bundle.js module 2600 `yD` ───
// Format: { id, models: [[sceneName,meshName,{flipX,flipY,flipZ,offset,scale,quaternion}]], detector, startOffset }
// Only includes parts that are relevant to Summer 5 or have detectors/starts.
// We include all parts in the yD array, extracted verbatim.

// Helper: create Vector3-like offset tuple
function v3(x, y, z) { return [x, y, z]; }

// Helper: quaternion from axis-angle
function quatFromAxisAngle(ax, ay, az, angle) {
  const s = Math.sin(angle / 2);
  return [ax * s, ay * s, az * s, Math.cos(angle / 2)];
}

// Helper: euler ZYX -> quaternion (simplified: only Z used in game)
function quatFromEulerZ(z) {
  return quatFromAxisAngle(0, 0, 1, z);
}

// Detector types (from main.bundle.js module 3080)
const C = { Checkpoint: 0, Finish: 1 };  // DetectorType

const PART_CONFIGS = [
  // ── Special ──────────────────────────────────────────────────────────────────
  // Start/Finish/Checkpoint from yD: id, models, detector, startOffset
  { id:T.Start,             models:[['Road','Start']],                                       detector:null, startOffset:v3(0,.35,1.35) },
  { id:T.StartWide,         models:[['RoadWide','StartWide']],                               detector:null, startOffset:v3(-10,.35,1.35) },
  { id:T.PlaneStart,        models:[['Planes','PlaneStart']],                                detector:null, startOffset:v3(0,.35,1.35) },
  { id:T.PlaneStartWide,    models:[['Planes','PlaneStartWide']],                            detector:null, startOffset:v3(-10,.35,1.35) },
  { id:T.Checkpoint,        models:[['Road','Checkpoint']],                                  detector:{type:C.Checkpoint,center:[0,2.2,0],size:[10.5,3.8,1]},   startOffset:null },
  { id:T.CheckpointWide,    models:[['RoadWide','CheckpointWide']],                          detector:{type:C.Checkpoint,center:[10,2.2,0],size:[30.6,3.8,1]},  startOffset:null },
  { id:T.PlaneCheckpoint,   models:[['Planes','PlaneCheckpoint']],                           detector:{type:C.Checkpoint,center:[0,2.2,0],size:[18.25,3.8,1]},  startOffset:null },
  { id:T.PlaneCheckpointWide,models:[['Planes','PlaneCheckpointWide']],                      detector:{type:C.Checkpoint,center:[10,2.2,0],size:[38.25,3.8,1]}, startOffset:null },
  { id:T.Finish,            models:[['Road','Finish']],                                      detector:{type:C.Finish,center:[0,2.2,0],size:[10.5,3.8,2]},       startOffset:null },
  { id:T.FinishWide,        models:[['RoadWide','FinishWide']],                              detector:{type:C.Finish,center:[10,2.2,0],size:[30.6,3.8,2]},      startOffset:null },
  { id:T.PlaneFinish,       models:[['Planes','PlaneFinish']],                              detector:{type:C.Finish,center:[0,2.2,0],size:[18.25,3.8,2]},      startOffset:null },
  { id:T.PlaneFinishWide,   models:[['Planes','PlaneFinishWide']],                           detector:{type:C.Finish,center:[10,2.2,0],size:[38.25,3.8,2]},     startOffset:null },

  // ── Road ─────────────────────────────────────────────────────────────────────
  { id:T.Straight,          models:[['Road','Straight']],                                    detector:null, startOffset:null },
  { id:T.StraightPillarBottom, models:[['Road','Straight'],['Pillar','SurfacePillarBottom']], detector:null, startOffset:null },
  { id:T.StraightPillarShort,  models:[['Road','Straight'],['Pillar','SurfacePillarShort']], detector:null, startOffset:null },
  { id:T.TurnSharp,         models:[['Road','TurnSharp']],                                   detector:null, startOffset:null },
  { id:T.TurnSharpPillarBottom, models:[['Road','TurnSharp'],['Pillar','SurfacePillarBottom']], detector:null, startOffset:null },
  { id:T.TurnSharpPillarShort,  models:[['Road','TurnSharp'],['Pillar','SurfacePillarShort']], detector:null, startOffset:null },
  { id:T.SlopeUp,           models:[['Road','SlopeUp']],                                     detector:null, startOffset:null },
  { id:T.SlopeUpLong,       models:[['Road','SlopeUpLong']],                                 detector:null, startOffset:null },
  { id:T.SlopeDown,         models:[['Road','SlopeDown']],                                   detector:null, startOffset:null },
  { id:T.SlopeDownLong,     models:[['Road','SlopeDownLong']],                               detector:null, startOffset:null },
  { id:T.Slope,             models:[['Road','Slope']],                                       detector:null, startOffset:null },
  { id:T.SlopeUpVertical,   models:[['Road','SlopeUpVertical']],                             detector:null, startOffset:null },
  { id:T.SlopeToVertical,   models:[['Road','SlopeToVertical']],                             detector:null, startOffset:null },
  { id:T.IntersectionT,     models:[['Road','IntersectionT']],                               detector:null, startOffset:null },
  { id:T.IntersectionTPillarBottom, models:[['Road','IntersectionT'],['Pillar','SurfacePillarBottom']], detector:null, startOffset:null },
  { id:T.IntersectionTPillarShort,  models:[['Road','IntersectionT'],['Pillar','SurfacePillarShort']], detector:null, startOffset:null },
  { id:T.IntersectionCross,  models:[['Road','IntersectionCross']],                           detector:null, startOffset:null },
  { id:T.IntersectionCrossPillarBottom, models:[['Road','IntersectionCross'],['Pillar','SurfacePillarBottom']], detector:null, startOffset:null },
  { id:T.IntersectionCrossPillarShort,  models:[['Road','IntersectionCross'],['Pillar','SurfacePillarShort']], detector:null, startOffset:null },
  { id:T.IntersectionY,     models:[['Road','IntersectionY']],                               detector:null, startOffset:null },
  { id:T.IntersectionYLong, models:[['Road','IntersectionYLong']],                           detector:null, startOffset:null },
  { id:T.StraightTilted,    models:[['Road','Straight',{offset:v3(0,5,0),scale:v3(1,.894425810573391,1),quaternion:quatFromEulerZ(-.46364760900081)}]], detector:null, startOffset:null },
  { id:T.ToTiltedLeft,      models:[['Road','ToTilted',{flipX:true,offset:v3(0,5,0)}]],       detector:null, startOffset:null },
  { id:T.ToTiltedRight,     models:[['Road','ToTilted',{offset:v3(0,5,0)}]],                  detector:null, startOffset:null },

  // ── Road Turns ───────────────────────────────────────────────────────────────
  { id:T.TurnShort,         models:[['Road','TurnShort']],                                   detector:null, startOffset:null },
  { id:T.TurnLong,          models:[['Road','TurnLong']],                                    detector:null, startOffset:null },
  { id:T.TurnLong2,         models:[['Road','TurnLong2']],                                   detector:null, startOffset:null },
  { id:T.TurnLong3,         models:[['Road','TurnLong3']],                                   detector:null, startOffset:null },
  { id:T.TurnSLeft,         models:[['Road','TurnS',{flipX:true}]],                           detector:null, startOffset:null },
  { id:T.TurnSRight,        models:[['Road','TurnS']],                                       detector:null, startOffset:null },
  { id:T.TurnSLongLeft,     models:[['Road','TurnSLong',{flipX:true}]],                       detector:null, startOffset:null },
  { id:T.TurnSLongRight,    models:[['Road','TurnSLong']],                                   detector:null, startOffset:null },
  { id:T.TurnShortLeftWide, models:[['RoadWide','TurnShortLeftWide']],                        detector:null, startOffset:null },
  { id:T.TurnShortRightWide,models:[['RoadWide','TurnShortRightWide']],                       detector:null, startOffset:null },
  { id:T.TurnLongLeftWide,  models:[['RoadWide','TurnLongLeftWide']],                         detector:null, startOffset:null },
  { id:T.TurnLongRightWide, models:[['RoadWide','TurnLongRightWide']],                        detector:null, startOffset:null },
  { id:T.TurnShortTilted,   models:[['Road','TurnShortTilted']],                              detector:null, startOffset:null },
  { id:T.TurnLongTilted,    models:[['Road','TurnLongTilted']],                               detector:null, startOffset:null },
  { id:T.TurnLong2Tilted,   models:[['Road','TurnLong2Tilted']],                              detector:null, startOffset:null },
  { id:T.TurnLong3Tilted,   models:[['Road','TurnLong3Tilted']],                              detector:null, startOffset:null },

  // ── Road Wide ────────────────────────────────────────────────────────────────
  { id:T.ToWideMiddle,      models:[['RoadWide','ToWideMiddle']],                             detector:null, startOffset:null },
  { id:T.ToWideLeft,        models:[['RoadWide','ToWideSide',{flipX:true}]],                  detector:null, startOffset:null },
  { id:T.ToWideRight,       models:[['RoadWide','ToWideSide']],                               detector:null, startOffset:null },
  { id:T.ToWideDouble,      models:[['RoadWide','ToWideDouble']],                             detector:null, startOffset:null },
  { id:T.ToWideDiagonal,    models:[['RoadWide','ToWideDiagonal']],                           detector:null, startOffset:null },
  { id:T.StraightWide,      models:[['RoadWide','StraightWide']],                             detector:null, startOffset:null },
  { id:T.InnerCornerWide,   models:[['RoadWide','InnerCornerWide']],                          detector:null, startOffset:null },
  { id:T.OuterCornerWide,   models:[['RoadWide','OuterCornerWide']],                          detector:null, startOffset:null },
  { id:T.SlopeUpLeftWide,   models:[['RoadWide','SlopeUpWide',{flipX:true}]],                 detector:null, startOffset:null },
  { id:T.SlopeUpRightWide,  models:[['RoadWide','SlopeUpWide']],                              detector:null, startOffset:null },
  { id:T.SlopeUpLongLeftWide,  models:[['RoadWide','SlopeUpLongWide',{flipX:true}]],          detector:null, startOffset:null },
  { id:T.SlopeUpLongRightWide, models:[['RoadWide','SlopeUpLongWide']],                       detector:null, startOffset:null },
  { id:T.SlopeDownLeftWide, models:[['RoadWide','SlopeDownWide',{flipX:true}]],               detector:null, startOffset:null },
  { id:T.SlopeDownRightWide,models:[['RoadWide','SlopeDownWide']],                            detector:null, startOffset:null },
  { id:T.SlopeDownLongLeftWide, models:[['RoadWide','SlopeDownLongWide',{flipX:true}]],       detector:null, startOffset:null },
  { id:T.SlopeDownLongRightWide,models:[['RoadWide','SlopeDownLongWide']],                    detector:null, startOffset:null },
  { id:T.SlopeLeftWide,     models:[['RoadWide','SlopeWide',{flipX:true}]],                   detector:null, startOffset:null },
  { id:T.SlopeRightWide,    models:[['RoadWide','SlopeWide']],                                detector:null, startOffset:null },
  { id:T.SlopeUpVerticalLeftWide,  models:[['RoadWide','SlopeUpVerticalWide']],               detector:null, startOffset:null },
  { id:T.SlopeUpVerticalRightWide, models:[['RoadWide','SlopeUpVerticalWide',{flipX:true}]],  detector:null, startOffset:null },
  { id:T.SlopeToVerticalLeftWide,  models:[['RoadWide','SlopeToVerticalWide',{flipX:true}]],  detector:null, startOffset:null },
  { id:T.SlopeToVerticalRightWide, models:[['RoadWide','SlopeToVerticalWide']],               detector:null, startOffset:null },

  // ── Plane ────────────────────────────────────────────────────────────────────
  { id:T.Plane,             models:[['Planes','Plane']],                                      detector:null, startOffset:null },
  // PlanePillarBottom/Short (23/24) = Plane + SurfacePillar merged (from yD array)
  { id:T.PlanePillarBottom, models:[['Planes','Plane'],['Pillar','SurfacePillarBottom']],     detector:null, startOffset:null },
  { id:T.PlanePillarShort,  models:[['Planes','Plane'],['Pillar','SurfacePillarShort']],      detector:null, startOffset:null },
  { id:T.HalfPlane,         models:[['Planes','HalfPlane']],                                  detector:null, startOffset:null },
  { id:T.QuarterPlane,      models:[['Planes','QuarterPlane']],                               detector:null, startOffset:null },
  { id:T.PlaneCorner,       models:[['Planes','PlaneCorner']],                                detector:null, startOffset:null },
  { id:T.PlaneSlopeUp,      models:[['Planes','PlaneSlopeUp']],                               detector:null, startOffset:null },
  { id:T.PlaneSlopeUpLong,  models:[['Planes','PlaneSlopeUpLong']],                           detector:null, startOffset:null },
  { id:T.PlaneSlopeDown,    models:[['Planes','PlaneSlopeDown']],                             detector:null, startOffset:null },
  { id:T.PlaneSlopeDownLong,models:[['Planes','PlaneSlopeDownLong']],                         detector:null, startOffset:null },
  { id:T.PlaneSlope,        models:[['Planes','PlaneSlope']],                                 detector:null, startOffset:null },
  { id:T.HalfPlaneSlopeBottomLeft,  models:[['Planes','HalfPlaneSlopeBottom']],               detector:null, startOffset:null },
  { id:T.HalfPlaneSlopeBottomRight, models:[['Planes','HalfPlaneSlopeBottom',{flipX:true}]], detector:null, startOffset:null },
  { id:T.HalfPlaneSlopeTopLeft,     models:[['Planes','HalfPlaneSlopeTop',{flipX:true}]],    detector:null, startOffset:null },
  { id:T.HalfPlaneSlopeTopRight,    models:[['Planes','HalfPlaneSlopeTop']],                  detector:null, startOffset:null },
  { id:T.PlaneSlopeVerticalBottom,  models:[['Planes','PlaneSlopeVertical']],                 detector:null, startOffset:null },
  { id:T.PlaneSlopeToVertical,      models:[['Planes','PlaneSlopeToVertical']],               detector:null, startOffset:null },
  { id:T.PlaneBridge,       models:[['Planes','PlaneBridge']],                                detector:null, startOffset:null },
  { id:T.PlaneBridgeCorner, models:[['Planes','PlaneBridgeCorner']],                          detector:null, startOffset:null },
  { id:T.PlaneBridgeIntersectionT,    models:[['Planes','PlaneBridgeIntersectionT']],         detector:null, startOffset:null },
  { id:T.PlaneBridgeIntersectionCross,models:[['Planes','PlaneBridgeIntersectionCross']],     detector:null, startOffset:null },
  { id:T.PlaneWall,         models:[['Planes','PlaneWall']],                                  detector:null, startOffset:null },
  { id:T.PlaneWallCorner,   models:[['Planes','PlaneWallCorner']],                            detector:null, startOffset:null },
  { id:T.PlaneWallInnerCorner,models:[['Planes','PlaneWallInnerCorner']],                     detector:null, startOffset:null },
  { id:T.PlaneWallSlopeLeft,       models:[['Planes','PlaneWallSlope']],                      detector:null, startOffset:null },
  { id:T.PlaneWallSlopeRight,      models:[['Planes','PlaneWallSlope',{flipX:true}]],         detector:null, startOffset:null },
  { id:T.PlaneWallSlopeUpLeft,     models:[['Planes','PlaneWallSlopeUp']],                    detector:null, startOffset:null },
  { id:T.PlaneWallSlopeUpRight,    models:[['Planes','PlaneWallSlopeUp',{flipX:true}]],       detector:null, startOffset:null },
  { id:T.PlaneWallSlopeDownLeft,   models:[['Planes','PlaneWallSlopeDown']],                  detector:null, startOffset:null },
  { id:T.PlaneWallSlopeDownRight,  models:[['Planes','PlaneWallSlopeDown',{flipX:true}]],     detector:null, startOffset:null },
  { id:T.PlaneWallSlopeUpLongLeft,   models:[['Planes','PlaneWallSlopeUpLong']],              detector:null, startOffset:null },
  { id:T.PlaneWallSlopeUpLongRight,  models:[['Planes','PlaneWallSlopeUpLong',{flipX:true}]], detector:null, startOffset:null },
  { id:T.PlaneWallSlopeDownLongLeft, models:[['Planes','PlaneWallSlopeDownLong']],            detector:null, startOffset:null },
  { id:T.PlaneWallSlopeDownLongRight,models:[['Planes','PlaneWallSlopeDownLong',{flipX:true}]],detector:null, startOffset:null },

  // ── Block ────────────────────────────────────────────────────────────────────
  { id:T.Block,             models:[['Blocks','Block']],                                      detector:null, startOffset:null },
  { id:T.HalfBlock,         models:[['Blocks','HalfBlock']],                                  detector:null, startOffset:null },
  { id:T.QuarterBlock,      models:[['Blocks','QuarterBlock']],                               detector:null, startOffset:null },
  { id:T.BlockSlopedDown,   models:[['Blocks','BlockSlopedDown']],                            detector:null, startOffset:null },
  { id:T.BlockSlopedDownInnerCorner,models:[['Blocks','BlockSlopedDownInnerCorner']],         detector:null, startOffset:null },
  { id:T.BlockSlopedDownOuterCorner,models:[['Blocks','BlockSlopedDownOuterCorner']],         detector:null, startOffset:null },
  { id:T.BlockSlopedUp,     models:[['Blocks','BlockSlopedUp']],                              detector:null, startOffset:null },
  { id:T.BlockSlopedUpInnerCorner,models:[['Blocks','BlockSlopedUpInnerCorner']],             detector:null, startOffset:null },
  { id:T.BlockSlopedUpOuterCorner,models:[['Blocks','BlockSlopedUpOuterCorner']],             detector:null, startOffset:null },
  { id:T.HalfBlockSlopeBottomLeft,  models:[['Blocks','HalfBlockSlopeBottom']],               detector:null, startOffset:null },
  { id:T.HalfBlockSlopeBottomRight, models:[['Blocks','HalfBlockSlopeBottom',{flipX:true}]], detector:null, startOffset:null },
  { id:T.HalfBlockSlopeTopLeft,     models:[['Blocks','HalfBlockSlopeTop',{flipX:true}]],    detector:null, startOffset:null },
  { id:T.HalfBlockSlopeTopRight,    models:[['Blocks','HalfBlockSlopeTop']],                  detector:null, startOffset:null },
  { id:T.BlockSlopeDown,    models:[['Blocks','BlockSlopeDown']],                             detector:null, startOffset:null },
  { id:T.BlockSlopeUp,      models:[['Blocks','BlockSlopeUp']],                               detector:null, startOffset:null },
  { id:T.BlockSlopeDownLong,models:[['Blocks','BlockSlopeDownLong']],                         detector:null, startOffset:null },
  { id:T.BlockSlopeUpLong,  models:[['Blocks','BlockSlopeUpLong']],                           detector:null, startOffset:null },
  { id:T.BlockSlopeVerticalTop,   models:[['Blocks','BlockSlopeVertical',{flipY:true}]],      detector:null, startOffset:null },
  { id:T.BlockSlopeVerticalBottom,models:[['Blocks','BlockSlopeVertical']],                   detector:null, startOffset:null },
  { id:T.BlockSlopeToVertical,    models:[['Blocks','BlockSlopeToVertical']],                 detector:null, startOffset:null },
  { id:T.BlockSlopeVerticalCornerTop,    models:[['Blocks','BlockSlopeVerticalCornerBottom',{flipY:true}]], detector:null, startOffset:null },
  { id:T.BlockSlopeVerticalCornerBottom, models:[['Blocks','BlockSlopeVerticalCornerBottom']], detector:null, startOffset:null },
  { id:T.BlockSlopeVerticalInnerCornerTop,    models:[['Blocks','BlockSlopeVerticalInnerCorner',{flipY:true}]], detector:null, startOffset:null },
  { id:T.BlockSlopeVerticalInnerCornerBottom, models:[['Blocks','BlockSlopeVerticalInnerCorner']], detector:null, startOffset:null },
  { id:T.BlockInnerCorner,  models:[['Blocks','BlockInnerCorner']],                           detector:null, startOffset:null },
  { id:T.BlockOuterCorner,  models:[['Blocks','BlockOuterCorner']],                           detector:null, startOffset:null },
  { id:T.BlockBridge,       models:[['Blocks','BlockBridge']],                                detector:null, startOffset:null },
  { id:T.BlockBridgeCorner, models:[['Blocks','BlockBridgeCorner']],                          detector:null, startOffset:null },
  { id:T.BlockBridgeIntersectionT,    models:[['Blocks','BlockBridgeIntersectionT']],         detector:null, startOffset:null },
  { id:T.BlockBridgeIntersectionCross,models:[['Blocks','BlockBridgeIntersectionCross']],     detector:null, startOffset:null },

  // ── WallTrack ────────────────────────────────────────────────────────────────
  { id:T.WallTrackTop,      models:[['WallTrack','WallTrackBottom',{flipY:true}]],            detector:null, startOffset:null },
  { id:T.WallTrackMiddle,   models:[['WallTrack','WallTrackMiddle']],                         detector:null, startOffset:null },
  { id:T.WallTrackBottom,   models:[['WallTrack','WallTrackBottom']],                         detector:null, startOffset:null },
  { id:T.WallTrackSlopeToVertical, models:[['WallTrack','WallTrackSlopeToVertical']],          detector:null, startOffset:null },
  { id:T.WallTrackTopCorner,      models:[['WallTrack','WallTrackBottomCorner',{flipY:true}]], detector:null, startOffset:null },
  { id:T.WallTrackMiddleCorner,   models:[['WallTrack','WallTrackMiddleCorner']],              detector:null, startOffset:null },
  { id:T.WallTrackBottomCorner,   models:[['WallTrack','WallTrackBottomCorner']],              detector:null, startOffset:null },
  { id:T.WallTrackTopInnerCorner,    models:[['WallTrack','WallTrackBottomInnerCorner',{flipY:true}]], detector:null, startOffset:null },
  { id:T.WallTrackInnerCorner,       models:[['WallTrack','WallTrackInnerCorner']],           detector:null, startOffset:null },
  { id:T.WallTrackBottomInnerCorner, models:[['WallTrack','WallTrackBottomInnerCorner']],     detector:null, startOffset:null },
  { id:T.WallTrackFloor,        models:[['WallTrack','WallTrackFloor']],                      detector:null, startOffset:null },
  { id:T.WallTrackCeiling,      models:[['WallTrack','WallTrackCeiling']],                    detector:null, startOffset:null },
  { id:T.WallTrackFloorCorner,  models:[['WallTrack','WallTrackFloorCorner']],                detector:null, startOffset:null },
  { id:T.WallTrackCeilingCorner,models:[['WallTrack','WallTrackCeilingCorner']],              detector:null, startOffset:null },
  { id:T.WallTrackFloorPlaneCorner,   models:[['WallTrack','WallTrackFloorPlaneCorner']],     detector:null, startOffset:null },
  { id:T.WallTrackCeilingPlaneCorner, models:[['WallTrack','WallTrackCeilingPlaneCorner']],   detector:null, startOffset:null },

  // ── Pillar ───────────────────────────────────────────────────────────────────
  { id:T.PillarTop,    models:[['Pillar','PillarTop']],                                       detector:null, startOffset:null },
  { id:T.PillarMiddle, models:[['Pillar','PillarMiddle']],                                    detector:null, startOffset:null },
  { id:T.PillarBottom, models:[['Pillar','PillarBottom']],                                    detector:null, startOffset:null },
  { id:T.PillarShort,  models:[['Pillar','PillarShort']],                                     detector:null, startOffset:null },
  { id:T.PillarBranch1,models:[['Pillar','PillarBranch1']],                                   detector:null, startOffset:null },
  { id:T.PillarBranch2,models:[['Pillar','PillarBranch2']],                                   detector:null, startOffset:null },
  { id:T.PillarBranch3,models:[['Pillar','PillarBranch3']],                                   detector:null, startOffset:null },
  { id:T.PillarBranch4,models:[['Pillar','PillarBranch4']],                                   detector:null, startOffset:null },
  { id:T.PillarBranch1Top,    models:[['Pillar','PillarBranch1Top']],                         detector:null, startOffset:null },
  { id:T.PillarBranch1Bottom, models:[['Pillar','PillarBranch1Bottom']],                      detector:null, startOffset:null },
  { id:T.PillarBranch1Middle, models:[['Pillar','PillarBranch1Middle']],                      detector:null, startOffset:null },
  { id:T.PillarBranch2Top,    models:[['Pillar','PillarBranch2Top']],                         detector:null, startOffset:null },
  { id:T.PillarBranch2Middle, models:[['Pillar','PillarBranch2Middle']],                      detector:null, startOffset:null },
  { id:T.PillarBranch2Bottom, models:[['Pillar','PillarBranch2Bottom']],                      detector:null, startOffset:null },
  { id:T.PillarBranch3Top,    models:[['Pillar','PillarBranch3Top']],                         detector:null, startOffset:null },
  { id:T.PillarBranch3Middle, models:[['Pillar','PillarBranch3Middle']],                      detector:null, startOffset:null },
  { id:T.PillarBranch3Bottom, models:[['Pillar','PillarBranch3Bottom']],                      detector:null, startOffset:null },
  { id:T.PillarBranch4Top,    models:[['Pillar','PillarBranch4Top']],                         detector:null, startOffset:null },
  { id:T.PillarBranch4Middle, models:[['Pillar','PillarBranch4Middle']],                      detector:null, startOffset:null },
  { id:T.PillarBranch4Bottom, models:[['Pillar','PillarBranch4Bottom']],                      detector:null, startOffset:null },
  { id:T.PillarBranch5,       models:[['Pillar','PillarBranch5']],                            detector:null, startOffset:null },
  { id:T.PillarBranch5Top,    models:[['Pillar','PillarBranch5Top']],                         detector:null, startOffset:null },
  { id:T.PillarBranch5Middle, models:[['Pillar','PillarBranch5Middle']],                      detector:null, startOffset:null },
  { id:T.PillarBranch5Bottom, models:[['Pillar','PillarBranch5Bottom']],                      detector:null, startOffset:null },
  { id:T.PillarTopSlope,   models:[['Pillar','PillarTopSlope']],                              detector:null, startOffset:null },
  { id:T.PillarShortSlope, models:[['Pillar','PillarShortSlope']],                            detector:null, startOffset:null },

  // ── Signs ────────────────────────────────────────────────────────────────────
  // SignArrowLeft = SignArrowRight flipX; SignArrowDown = SignArrowUp flipY (from yD)
  { id:T.SignArrowLeft,  models:[['Signs','SignArrowRight',{flipX:true}]],                    detector:null, startOffset:null },
  { id:T.SignArrowRight, models:[['Signs','SignArrowRight']],                                 detector:null, startOffset:null },
  { id:T.SignArrowUp,    models:[['Signs','SignArrowUp']],                                    detector:null, startOffset:null },
  { id:T.SignArrowDown,  models:[['Signs','SignArrowUp',{flipY:true}]],                       detector:null, startOffset:null },
  { id:T.SignWarning,    models:[['Signs','SignWarning']],                                    detector:null, startOffset:null },
  { id:T.SignWrongWay,   models:[['Signs','SignWrongWay']],                                   detector:null, startOffset:null },
];

// ── Car collision shape ───────────────────────────────────────────────────────
// massOffset = 0.6 (from ot.massOffset = .6 in main.bundle.js)
// The car model's Collision mesh is read via toNonIndexed(), position array -> flat list
console.error('\nLoading car.glb...');
const carDoc = await io.read(resolve(assetDir, 'car.glb'));
const carRoot = carDoc.getRoot();
let carCollisionMesh = null;
for (const mesh of carRoot.listMeshes()) {
  if (mesh.getName() === 'Collision') { carCollisionMesh = mesh; break; }
}
if (!carCollisionMesh) throw new Error('Collision mesh not found in car.glb');

// Extract car collision vertices using toNonIndexed() expansion — same as the
// game's `nt` function: e.geometry.toNonIndexed() → position.array
// (The game validates the result with SHA-256 checksum c12d4421...)
const carVerts = [];
for (const prim of carCollisionMesh.listPrimitives()) {
  const posAcc = prim.getAttribute('POSITION');
  if (!posAcc) continue;
  const pos = posAcc.getArray();
  const idxAcc = prim.getIndices();
  if (idxAcc) {
    // Expand: for each index, emit the corresponding vertex (toNonIndexed)
    const idx = idxAcc.getArray();
    for (let i = 0; i < idx.length; i++) {
      const vi = idx[i] * 3;
      carVerts.push(pos[vi], pos[vi + 1], pos[vi + 2]);
    }
  } else {
    for (let i = 0; i < pos.length; i++) carVerts.push(pos[i]);
  }
}
console.error(`  car collision verts: ${carVerts.length} floats (${carVerts.length / 3} vertices, expanded)`);

// ── Process each part config ──────────────────────────────────────────────────
console.error('\nExtracting part geometries...');
const parts = {};
const errors = [];

for (const cfg of PART_CONFIGS) {
  const id = cfg.id;
  if (id == null) continue;
  if (parts[id] !== undefined) {
    // Duplicate id — skip (some parts share numeric IDs in different contexts)
    continue;
  }

  try {
    // Merge all model meshes for this part (like the game's mergeGeometries)
    const meshArrays = [];
    for (const modelSpec of cfg.models) {
      const [sceneName, meshName, opts = {}] = modelSpec;
      const verts = extractMeshVertices(sceneName, meshName, opts);
      meshArrays.push(verts);
    }
    const merged = mergeVerts(...meshArrays);

    parts[id] = {
      verts: Array.from(merged),
      detector: cfg.detector,
      startOffset: cfg.startOffset,
    };
    process.stderr.write(`  [OK] id=${id} (${merged.length/3|0} vertices, ${merged.length} floats)\n`);
  } catch (e) {
    errors.push({ id, msg: e.message });
    process.stderr.write(`  [FAIL] id=${id}: ${e.message}\n`);
  }
}

// ── Write output JSON ─────────────────────────────────────────────────────────
const output = {
  massOffset: 0.6,
  carVerts: Array.from(carVerts),
  parts,
};

writeFileSync(outPath, JSON.stringify(output));
console.error(`\nWrote ${outPath}`);
console.error(`  ${Object.keys(parts).length} part types extracted`);
if (errors.length > 0) {
  console.error(`  ${errors.length} errors:`);
  for (const e of errors) console.error(`    id=${e.id}: ${e.msg}`);
}

// Print summary to stdout
console.log(JSON.stringify({
  ok: errors.length === 0,
  partsExtracted: Object.keys(parts).length,
  carVerts: carVerts.length,
  errors,
}));
