import { portraitWheelScale } from "../../lib/portrait-motion";
import { createParticles, portraitDistance as distance } from "./particles";
import studyAngles from "./cameras.json";
import { grainTile, stipple, grainSpacing } from "./stipple";
import { angles, createOrbit, tour } from "./angles";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

const unit = 0.0002;
const minZoom = 0.58,
  maxZoom = 3.6,
  zoomStep = 1.22;

// Both limits cut a step short. Keep the full stops anchored to 1× so
// reversing at either limit retraces the same scales.
const zoomStops = [1];
for (let scale = zoomStep; scale < maxZoom; scale *= zoomStep)
  zoomStops.push(scale);
for (let scale = 1 / zoomStep; scale > minZoom; scale /= zoomStep)
  zoomStops.unshift(scale);

export async function mountPortrait(
  canvas: HTMLCanvasElement,
  bytes: ArrayBuffer,
  onSpinChange: (active: boolean) => void,
  onView: (id: number | null) => void,
  signal: AbortSignal,
  onZoom?: (magnified: boolean, limit: "min" | "max" | null) => void,
  surface?: { stipple: typeof stipple; createParticles: typeof createParticles },
) {
  const { scene: portrait, parser } = await new GLTFLoader().parseAsync(
    bytes,
    "",
  );
  const stage = canvas.parentElement!;
  const meshes: THREE.Mesh[] = [];
  portrait.traverse((object) => {
    if (object instanceof THREE.Mesh) meshes.push(object);
  });
  function releaseModel() {
    for (const mesh of meshes) {
      mesh.geometry.dispose();
      (mesh.material as THREE.Material).dispose();
    }
  }
  const particleView = portrait.userData.particleView;
  // Intermediate meshes used by the offline fitting tool have no points.
  const samples: ArrayBuffer | undefined = Number.isInteger(particleView)
    ? await parser.getDependency("bufferView", particleView)
    : undefined;
  const poses = samples ? angles : studyAngles;
  if (signal.aborted) {
    releaseModel();
    throw new DOMException("Cancelled", "AbortError");
  }
  // Resolve subpixel silhouettes on standard displays. The native pixel
  // grid already supplies the extra coverage samples on high-DPI screens.
  const renderer = new THREE.WebGLRenderer({
    canvas,
    alpha: true,
    antialias: window.devicePixelRatio < 1.6,
  });
  renderer.toneMapping = THREE.NoToneMapping;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 2, 3.4);
  camera.position.z = distance;
  scene.add(portrait);
  const tile = grainTile();
  const layers = { value: new THREE.Vector3() };
  const size = { value: 1 },
    density = { value: 1 },
    zoomFilter = { value: 0 };
  let pixelsPerGrain = 1;
  let uprightScale = 1,
    framing = 1,
    tangent = 1;
  const diagnostic =
    process.env.NODE_ENV === "development"
      ? new URLSearchParams(window.location.search).get("diagnostic")
      : null;
  const pass =
    diagnostic === "constant" || diagnostic === "unlit" || diagnostic === "solid"
      ? diagnostic
      : null;
  const rendererStyle = surface ?? { stipple, createParticles };
  for (const mesh of meshes) {
    (mesh.material as THREE.Material).dispose();
    mesh.material = rendererStyle.stipple(mesh, tile, layers, size, density, zoomFilter, pass);
  }
  const cloud =
    samples && rendererStyle.createParticles(samples, size, density, zoomFilter, pass);
  if (cloud) {
    // Draw the attached dots after the amber glass has written its depth.
    cloud.visible = pass !== "solid";
    cloud.renderOrder = 1;
    portrait.add(cloud);
  }
  const contacts = new Map<number, THREE.Vector2>();
  const pan = new THREE.Vector2();
  const panTarget = new THREE.Vector2();
  let panning = false;
  let opticalOffset = 0,
    frameSpan = 0;
  const axis = new THREE.Vector3();
  let frame = 0,
    last = 0,
    playing = false;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const wrap = (n: number) => THREE.MathUtils.euclideanModulo(n, tour.length);
  const sample = createOrbit(poses);
  const euler = new THREE.Euler();
  const gate = new THREE.Vector3(0, 0, 1),
    gateTarget = gate.clone();
  function orient([yaw, pitch, roll]: number[], result: THREE.Quaternion) {
    const rad = THREE.MathUtils.degToRad;
    return result.setFromEuler(
      euler.set(rad(pitch), rad(yaw), rad(roll), "ZXY"),
    );
  }
  const stops = tour.map((id) => orient(poses[id - 1], new THREE.Quaternion()));
  const target = new THREE.Quaternion();
  let cursor = 0,
    destination = 0,
    velocity = 0,
    zoom = 1;
  let mode: "tour" | "preset" | "free" = "tour";
  let shown: number | null = 2;
  function render(time: number) {
    frame = 0;
    const dt = THREE.MathUtils.clamp((time - last) / 1000, 0.001, 0.05);
    last = time;
    const instant = reduced.matches;
    const ease = instant ? 1 : 1 - Math.exp(-dt * 15);
    let moving = playing;
    if (playing) portrait.rotateOnWorldAxis(axis.set(0, 1, 0), dt * 0.32);
    if (mode !== "free" && (cursor !== destination || velocity)) {
      // Critically damped travel in view units. Consecutive wheel events
      // keep their momentum. Interpolate adjacent rotations across the seam.
      const error = cursor - destination;
      const remaining = Math.abs(error);
      // Bound the time needed to catch up after a long wheel burst.
      const rate =
        34 - 12 * THREE.MathUtils.smoothstep(remaining, 0.05, 0.5);
      const decay = Math.exp(-rate * dt);
      const change = (velocity + rate * error) * dt;
      cursor = destination + (error + change) * decay;
      velocity = (velocity - rate * change) * decay;
      if (
        instant ||
        error * (cursor - destination) <= 0 ||
        (Math.abs(cursor - destination) < 0.005 && Math.abs(velocity) < 0.1)
      ) {
        cursor = destination = wrap(destination);
        velocity = 0;
      } else moving = true;
    }
    if (mode !== "free") {
      const pose = sample(cursor);
      orient(pose, mode === "preset" ? target : portrait.quaternion);
      gateTarget.set(pose[3], -pose[4], pose[5]);
    }
    if (!playing && mode !== "tour") {
      const rotation = portrait.quaternion;
      if (instant || rotation.angleTo(target) < 0.0004) {
        rotation.copy(target);
        if (mode === "preset") mode = "tour";
      } else {
        rotation.slerp(target, contacts.size ? 1 - Math.exp(-48 * dt) : ease);
        moving = true;
      }
    }
    if (
      mode === "tour" ||
      instant ||
      gate.distanceToSquared(gateTarget) < 0.00001
    )
      gate.copy(gateTarget);
    else {
      gate.lerp(gateTarget, ease);
      moving = true;
    }
    // Camera framing and dolly only. The portrait has a fixed origin and
    // physical dimensions, with one rotation shared by all its parts.
    const offset = (1395 * unit) / 512;
    camera.position
      .set(-offset * gate.x, -offset * gate.y, distance)
      .divideScalar(gate.z);
    // The crown and chin only need the full width during a roll. Ordinary
    // yaw, pitch and all 30 stops stay at the same larger mobile scale.
    const { x, y, z, w } = portrait.quaternion;
    const roll = Math.abs(2 * (x * y - z * w));
    const fit =
      1 +
      (uprightScale - 1) * (1 - THREE.MathUtils.smoothstep(roll, 0.23, 0.68));
    if (framing !== fit) {
      framing = fit;
      camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(tangent / framing));
      camera.updateProjectionMatrix();
    }
    if (camera.zoom !== zoom || !pan.equals(panTarget)) {
      // Interpolate scale and translation together so the point between
      // two fingers stays put throughout the gesture, including its tail.
      const snap =
        instant ||
        contacts.size === 2 ||
        (panning && contacts.size === 1) ||
        (Math.abs(camera.zoom - zoom) * frameSpan < 0.25 &&
          pan.distanceToSquared(panTarget) < 0.0625);
      if (snap) {
        camera.zoom = zoom;
        pan.copy(panTarget);
      } else {
        const zoomEase = 1 - Math.exp(-28 * dt);
        camera.zoom += (zoom - camera.zoom) * zoomEase;
        pan.lerp(panTarget, zoomEase);
        moving = true;
      }
      frameCamera();
    }
    // The last fraction of a degree still moves the visible dots. Only
    // report a stop when the exact camera and rotation have been applied.
    const aligned = mode === "free" && !playing && !moving
      ? stops.findIndex((stop) => stop.angleTo(portrait.quaternion) < 0.0004)
      : -1;
    const id =
      mode === "tour" && cursor === destination && Number.isInteger(cursor)
        ? tour[wrap(cursor)]
        : tour[aligned] ?? null;
    if (shown !== id) {
      shown = id;
      onView(id);
    }
    // Reveal finer grains every half octave. At a level boundary the
    // second layer becomes the first, with identical texture coordinates.
    // Ignore the small framing corrections in the tour so that rotating
    // never swaps particles or pulses the contrast.
    const screen = THREE.MathUtils.smoothstep(pixelsPerGrain, 2.24, 4.37);
    // At inspection distance, introduce the next grain layer before
    // the enlarged grains merge. Keep native spacing at rest.
    const inspection = THREE.MathUtils.smoothstep(camera.zoom, 1.15, 2.6);
    const spacing =
      (2.19 + 1.14 * screen) *
      camera.zoom ** (0.31 - inspection * (0.16 - 0.02 * screen));
    const level = 2 * Math.log2((pixelsPerGrain * camera.zoom) / spacing);
    let layer = Math.floor(level);
    let blend = THREE.MathUtils.smoothstep(level - layer, 0.05, 0.9);
    if (blend === 1) {
      layer++;
      blend = 0;
    }
    // Compensate for variance lost when combining two independent patterns.
    layers.value.set(
      2 ** (layer / 2),
      blend,
      1 / Math.sqrt(1 - 1.97 * blend * (1 - blend)),
    );
    // Convert sculpt units to the 2D portrait's 1278-row sampling grid.
    const pitch =
      ((pixelsPerGrain / (grainSpacing / unit)) * 0.96 * 1395) / 1278;
    density.value = pitch * camera.zoom * framing;
    // Preserve each original fleck's apparent diameter at native resolution.
    // Only cap magnification beyond the resting size, where finer grains
    // take over instead of stretching individual dots across the screen.
    const limit = Math.max(
      1.6 * renderer.getPixelRatio(),
      pitch * framing * 2.6,
    );
    size.value = THREE.MathUtils.clamp(
      density.value * 2.6,
      0.8 * renderer.getPixelRatio(),
      limit,
    );
    // Enlarging a tiny fleck increases its area before the diameter cap
    // takes effect. Preserve the original texture contrast through that
    // transition. Use the fitted scale so preset framing cannot pulse it.
    const pixelRatio = renderer.getPixelRatio();
    const fittedSize = Math.max(0.8 * pixelRatio, pitch * 2.6);
    const enlargedSize = Math.min(pitch * 2.6 * camera.zoom, 1.6 * pixelRatio);
    const areaGain = 1 - (fittedSize / enlargedSize) ** 2;
    zoomFilter.value = THREE.MathUtils.clamp(areaGain, 0, 0.28);
    renderer.render(scene, camera);
    if (moving) requestRender();
  }
  function requestRender() {
    if (!frame) frame = requestAnimationFrame(render);
  }
  function frameCamera() {
    const { clientWidth: w, clientHeight: h } = canvas;
    camera.setViewOffset(w, h, -pan.x, opticalOffset - pan.y, w, h);
  }
  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas;
    const frameHeight = stage.clientHeight;
    if (!w || !h || !frameHeight) return;
    // The 2D layout reserves 60px and the 3D footer reserves 58px.
    // Keep the point centres on the same pixel grid at the default zoom.
    // Use the wider of the two margins for a sideways head. The fixed
    // grain coordinates are independent of the small change in framing.
    const height = (samples ? frameHeight - 2 : frameHeight) / 1395;
    const units = Math.min(w / 1440, height) / unit;
    uprightScale = Math.min(w / 1280, height) / (units * unit);
    camera.aspect = w / h;
    tangent = h / (2 * units * distance);
    camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(tangent / framing));
    // Centre the lens in the framing area, leaving the entire viewport
    // available for the curls and chin when the user zooms in or tilts.
    const offset = (h - frameHeight) / 2 - stage.offsetTop;
    opticalOffset =
      offset + (samples ? Math.round((frameHeight * 10) / 512) : 0);
    if (frameSpan) {
      const scale = Math.min(w, frameHeight) / frameSpan;
      pan.multiplyScalar(scale);
      panTarget.multiplyScalar(scale);
    }
    frameSpan = Math.min(w, frameHeight);
    frameCamera();
    // Match the drawing buffer to the display. Fractional browser
    // resampling softens small particles, especially on standard DPI.
    const ratio = Math.min(
      window.devicePixelRatio,
      Math.sqrt(16777216 / (w * h)),
    );
    if (renderer.getPixelRatio() !== ratio) renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    pixelsPerGrain = (grainSpacing * units * canvas.height) / h;
    requestRender();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  observer.observe(stage);
  resize();

  let wheelIdle: number | undefined;
  let remainder = 0;
  function freeze() {
    window.clearTimeout(wheelIdle);
    remainder = 0;
    mode = "free";
    gateTarget.copy(gate);
    velocity = 0;
    target.copy(portrait.quaternion);
    if (playing) {
      playing = false;
      onSpinChange(false);
    }
  }
  function spin(active: boolean) {
    freeze();
    last = performance.now();
    playing = active;
    if (active) onSpinChange(true);
    if (active) gateTarget.set(0, 0, 1);
    requestRender();
  }
  function preset(id: number) {
    freeze();
    panTarget.set(0, 0);
    mode = "preset";
    cursor = destination = tour.indexOf(id);
    last = performance.now();
    requestRender();
  }
  function reset() {
    freeze();
    camera.zoom = zoom = 1;
    onZoom?.(false, null);
    zoomModifier = false;
    pan.set(0, 0);
    panTarget.set(0, 0);
    frameCamera();
    cursor = destination = 0;
    mode = "tour";
    portrait.quaternion.identity();
    requestRender();
  }
  function setZoom(value: number) {
    const previous = zoom;
    zoom = THREE.MathUtils.clamp(value, minZoom, maxZoom);
    if (previous !== zoom)
      onZoom?.(
        zoom > 1,
        zoom === minZoom ? "min" : zoom === maxZoom ? "max" : null,
      );
  }
  function setPan(x: number, y: number, manual: boolean) {
    const limit = Math.max(manual ? 0.26 : 0, (zoom - 1) / 2) * frameSpan;
    panTarget.set(
      THREE.MathUtils.clamp(x, -limit, limit),
      THREE.MathUtils.clamp(y, -limit, limit),
    );
    requestRender();
  }
  function zoomTo(value: number, x = 0, y = 0, dx = 0, dy = 0) {
    const previous = zoom;
    setZoom(value);
    const scale = zoom / previous;
    setPan(
      (panTarget.x - x) * scale + x + dx,
      (panTarget.y - y) * scale + y + dy,
      value === previous,
    );
  }
  function stepZoom(direction: number) {
    // A pinch or Ctrl-scroll can leave the camera between stops.
    const next =
      direction > 0
        ? (zoomStops.find((scale) => scale > zoom) ?? maxZoom)
        : (zoomStops.findLast((scale) => scale < zoom) ?? minZoom);
    if (next !== zoom) zoomTo(next);
  }
  // Each finger sends a separate event. Measure the pair against the
  // start of the gesture so an intermediate clamp can't swallow a pan.
  let pinchSpan = 0,
    pinchZoom = 1;
  const pinchAnchor = new THREE.Vector2();
  const pinchMidpoint = new THREE.Vector2();
  function measurePinch() {
    const [a, b] = contacts.values();
    const rect = canvas.getBoundingClientRect();
    pinchMidpoint.set(
      (a.x + b.x - rect.width) / 2 - rect.left,
      (a.y + b.y - rect.height) / 2 - rect.top + opticalOffset,
    );
    return a.distanceTo(b);
  }
  function anchorPinch(span: number) {
    pinchSpan = span;
    pinchZoom = zoom;
    pinchAnchor.subVectors(pinchMidpoint, panTarget);
  }
  const rotation = new THREE.Quaternion();
  function turn(dx: number, dy: number) {
    const angle = Math.hypot(dx, dy);
    if (!angle) return;
    if (mode !== "free" || playing) freeze();
    // Keep a small drag over the glasses equally precise at close range.
    // Scale only the angle. The axis must stay normalised at every zoom.
    const radians = angle / Math.max(1, camera.zoom);
    target
      .premultiply(
        rotation.setFromAxisAngle(axis.set(dy / angle, dx / angle, 0), radians),
      )
      .normalize();
    requestRender();
  }
  function down(e: PointerEvent) {
    const auxiliary = e.button === 1 || e.button === 2;
    if (contacts.size >= 2 || (e.button !== 0 && !(auxiliary && zoom >= 1)))
      return;
    if (auxiliary) e.preventDefault();
    if (playing || cursor !== destination || mode === "preset") spin(false);
    panning = (e.shiftKey || auxiliary) && zoom >= 1 && !contacts.size;
    canvas.dataset.pointer = "";
    if (e.pointerType === "touch") stage.dataset.touching = "";
    canvas.setPointerCapture(e.pointerId);
    contacts.set(e.pointerId, new THREE.Vector2(e.clientX, e.clientY));
    if (contacts.size === 2) anchorPinch(measurePinch());
  }
  function move(e: PointerEvent) {
    const p = contacts.get(e.pointerId);
    if (!p) return;
    if (contacts.size === 1) {
      const scale =
        (Math.PI / Math.min(canvas.clientWidth, stage.clientHeight)) * 1.35;
      if (panning) zoomTo(zoom, 0, 0, e.clientX - p.x, e.clientY - p.y);
      else turn((e.clientX - p.x) * scale, (e.clientY - p.y) * scale);
      p.set(e.clientX, e.clientY);
    } else {
      p.set(e.clientX, e.clientY);
      const span = measurePinch();
      // Two contacts can initially report the same pixel. Wait for a
      // usable baseline instead of locking out the entire gesture.
      if (pinchSpan < 1) {
        if (span >= 1) anchorPinch(span);
        return;
      }
      setZoom((pinchZoom * span) / pinchSpan);
      const scale = zoom / pinchZoom;
      setPan(
        pinchMidpoint.x - pinchAnchor.x * scale,
        pinchMidpoint.y - pinchAnchor.y * scale,
        true,
      );
    }
  }
  function up(e: PointerEvent) {
    if (!contacts.delete(e.pointerId)) return;
    if (!contacts.size) {
      panning = false;
      delete stage.dataset.touching;
    }
    requestRender();
  }
  // Some browsers send the modifier on the keyboard event but drop it
  // from the corresponding trackpad/wheel event.
  let zoomModifier = false;
  function modifier(e: KeyboardEvent) {
    zoomModifier = e.ctrlKey || e.metaKey;
  }
  function blur() {
    zoomModifier = false;
    contacts.clear();
    panning = false;
    delete stage.dataset.touching;
    delete canvas.dataset.pointer;
  }
  function wheel(e: WheelEvent) {
    e.preventDefault();
    const scale = portraitWheelScale(e.deltaMode);
    const horizontal = Math.abs(e.deltaX) > Math.abs(e.deltaY);
    const steps = ((horizontal ? e.deltaX : e.deltaY) * scale) / 100;
    if (!steps) return;
    if (e.ctrlKey || e.metaKey || zoomModifier) {
      const rect = canvas.getBoundingClientRect();
      zoomTo(
        zoom * Math.exp(-0.2 * THREE.MathUtils.clamp(steps, -3, 3)),
        e.clientX - rect.left - rect.width / 2,
        e.clientY - rect.top - rect.height / 2 + opticalOffset,
      );
    } else if (horizontal) {
      // A horizontal swipe turns around the vertical axis only. Vertical
      // scrolling follows the complete tour, including the high/low views.
      turn(THREE.MathUtils.degToRad(steps * 18), 0);
    } else {
      // Resume the tour at the nearest orientation after a free drag.
      // Ease out the remaining tilt instead of cutting to a preset.
      if (mode === "free") {
        const nearest = stops.reduce(
          (best, q, i) =>
            q.angleTo(portrait.quaternion) <
            stops[best].angleTo(portrait.quaternion)
              ? i
              : best,
          0,
        );
        preset(tour[nearest]);
      }
      if (!frame) last = performance.now();
      // Preserve fractional input and whole notches even if multiple
      // wheel events arrive between rendered frames.
      // A legacy mouse detent can be 120 CSS pixels. Accumulating it as
      // 1.2 stops skips every sixth view. Keep trackpad fractions intact.
      const notches =
        e.deltaMode === 0 && e.deltaY % 120 === 0 ? e.deltaY / 120 : steps;
      // A pause can settle the displayed pose before the trackpad finishes
      // sending fractions. Carry the signed balance until a new pose
      // is explicitly chosen, even across multi-notch events.
      destination += remainder;
      remainder = 0;
      destination += notches;
      if (Math.abs(destination - Math.round(destination)) < 1e-7)
        destination = Math.round(destination);
      window.clearTimeout(wheelIdle);
      // Let a trackpad glide freely, then settle between gestures.
      if (!Number.isInteger(destination)) {
        wheelIdle = window.setTimeout(() => {
          // A negative half-notch must settle toward the previous stop
          // even if the interpolator has wrapped it into [0, tour.length).
          const stop =
            notches < 0
              ? Math.ceil(destination - 0.5)
              : Math.floor(destination + 0.5);
          remainder = destination - stop;
          destination = stop;
          last = performance.now();
          requestRender();
        }, 185);
      }
      requestRender();
    }
  }
  function key(event: KeyboardEvent) {
    if (
      event.defaultPrevented ||
      event.altKey ||
      event.metaKey ||
      event.ctrlKey
    )
      return;
    // Native type-ahead includes R and 0, both reset shortcuts on canvas.
    if (event.target instanceof HTMLSelectElement || event.isComposing) return;
    // Focused buttons still own arrows and Space.
    if (
      event.target !== canvas &&
      event.target !== document.body &&
      !["+", "=", "-", "r", "R", "0"].includes(event.key)
    )
      return;
    delete canvas.dataset.pointer;
    if (event.shiftKey && zoom >= 1) {
      const dx =
        Number(event.key === "ArrowRight") - Number(event.key === "ArrowLeft");
      const dy =
        Number(event.key === "ArrowDown") - Number(event.key === "ArrowUp");
      if (dx || dy) {
        zoomTo(zoom, 0, 0, dx * 50, dy * 50);
        event.preventDefault();
        return;
      }
    }
    const step = Math.PI / 8;
    switch (event.key) {
      case "ArrowLeft":
        turn(-step, 0);
        break;
      case "ArrowRight":
        turn(step, 0);
        break;
      case "ArrowUp":
        turn(0, -step);
        break;
      case "ArrowDown":
        turn(0, step);
        break;
      case "+":
      case "=":
        stepZoom(1);
        break;
      case "-":
        stepZoom(-1);
        break;
      case " ":
        if (!event.repeat) spin(!playing);
        break;
      case "r":
      case "R":
      case "0":
      case "Home":
        reset();
        break;
      default:
        return;
    }
    event.preventDefault();
  }
  const listeners = new AbortController();
  const options = { signal: listeners.signal };
  // Rotation owns this gesture. Prevent mobile browsers from treating its
  // release as a scroll fling and swallowing the next tap on the controls.
  canvas.addEventListener("touchmove", (event) => event.preventDefault(), {
    ...options,
    passive: false,
  });
  canvas.addEventListener("pointerdown", down, options);
  canvas.addEventListener("pointermove", move, options);
  canvas.addEventListener("lostpointercapture", up, options);
  canvas.addEventListener("pointercancel", up, options);
  canvas.addEventListener("pointerup", up, options);
  canvas.addEventListener(
    "contextmenu",
    (e) => {
      if (zoom >= 1 && e.button === 2) e.preventDefault();
    },
    options,
  );
  canvas.addEventListener(
    "auxclick",
    (e) => {
      if (zoom >= 1) e.preventDefault();
    },
    options,
  );
  canvas.addEventListener("blur", () => delete canvas.dataset.pointer, options);
  window.addEventListener("keydown", modifier, options);
  window.addEventListener("keyup", modifier, options);
  window.addEventListener("blur", blur, options);
  const viewport = stage.parentElement ?? stage;
  // Let controls handle their own input without rotating the portrait.
  viewport.addEventListener(
    "wheel",
    (event) => {
      if (event.target instanceof Element && event.target.closest("select, button"))
        return;
      wheel(event);
    },
    { ...options, passive: false, capture: true },
  );
  window.addEventListener("keydown", key, options);
  canvas.addEventListener("dblclick", reset, options);
  canvas.addEventListener("webglcontextrestored", requestRender, options);
  window.addEventListener("resize", resize, options);
  // Replay an exact pose and camera gate without animation timing jitter.
  // Return the local-to-clip matrix for tracking identical surface patches.
  const probe = canvas as HTMLCanvasElement & {
    portraitPose?: (pose: number[]) => number[];
  };
  if (pass || diagnostic === "shaded") {
    probe.portraitPose = ([yaw, pitch = 0, roll = 0, x = 0, y = 0, scale = 1]) => {
      freeze();
      cancelAnimationFrame(frame);
      orient([yaw, pitch, roll], target);
      portrait.quaternion.copy(target);
      gate.set(x, -y, scale);
      gateTarget.copy(gate);
      render(performance.now());
      return camera.projectionMatrix.clone()
        .multiply(camera.matrixWorldInverse)
        .multiply(portrait.matrixWorld)
        .toArray();
    };
  }
  return {
    reset,

    preset,
    spin,
    zoom: stepZoom,
    dispose() {
      window.clearTimeout(wheelIdle);
      if (probe.portraitPose) delete probe.portraitPose;
      listeners.abort();
      blur();
      observer.disconnect();
      cancelAnimationFrame(frame);
      releaseModel();

      cloud?.geometry.dispose();
      cloud?.material.dispose();
      tile.dispose();
      renderer.dispose();
    },
  };
}
