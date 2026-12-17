"use client";
import { useEffect, useRef, useState } from "react";
import { preload } from "react-dom";
import {
  ChevronDown,
  Maximize,
  Minimize,
  Minus,
  Plus,
  RotateCcw,
  Orbit,
  Pause,
} from "lucide-react";
import SceneLoading from "../../components/scene-loading";
import type { mountPortrait } from "./sculpture";
import { angles, angleLabel } from "./angles";
import { isPortraitGlb } from "./glb";
import { publishedModel } from "./model-url";
import styles from "./viewer.module.css";

const modelUrl =
  process.env.NODE_ENV === "development" ? "/face/model" : publishedModel;

// The original portrait distributes its stars around an elliptical ring.
const stars = Array.from({ length: 120 }, (_, i) => {
  const angle = i * 2.399963;
  const radius = 56 + ((i % 13) / 13) * 22;
  return (
    <circle
      key={i}
      cx={(50 + Math.cos(angle) * radius).toFixed(4)}
      cy={(50 + Math.sin(angle) * radius * 0.85).toFixed(4)}
      r={0.06 + (i % 5) * 0.008}
      opacity={0.14 + (i % 7) * 0.035}
    />
  );
});

export default function Viewer({ studio = false }: { studio?: boolean }) {
  if (modelUrl === publishedModel)
    preload(modelUrl, { as: "fetch", crossOrigin: "anonymous" });
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<Awaited<ReturnType<typeof mountPortrait>>>(null);
  const [view, setView] = useState<number | null>(2);
  const [playing, setPlaying] = useState(false);
  const [magnified, setMagnified] = useState(false);
  const [limit, setLimit] = useState<"min" | "max" | null>(null);
  const [full, setFull] = useState(false);
  const [canExpand, setCanExpand] = useState(false);
  const [status, setStatus] = useState("loading");
  const restoreFocus = useRef(false);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setCanExpand(!!document.fullscreenEnabled);
    const sync = () => setFull(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", sync);
    async function load() {
      let downloaded = false;
      try {
        const [response, module, surface] = await Promise.all([
          fetch(modelUrl, {
            signal: controller.signal,
            cache: attempt ? "reload" : "default",
          }),
          import("./sculpture"),
          studio ? import("../face-v2/surface") : undefined,
        ]);
        if (!response.ok) throw Error("Model unavailable");
        const bytes = await response.arrayBuffer();
        if (!isPortraitGlb(bytes)) throw Error("Incomplete model");
        downloaded = true;
        if (controller.signal.aborted) return;
        const model = await module.mountPortrait(
          canvas.current,
          bytes,
          setPlaying,
          setView,
          controller.signal,
          (active, atLimit) => {
            setMagnified(active);
            setLimit(atLimit);
          },
          surface,
        );
        if (controller.signal.aborted) {
          model.dispose();
          return;
        }
        scene.current = model;
        setStatus("ready");
      } catch {
        if (!controller.signal.aborted) {
          setStatus(
            downloaded
              ? "The portrait couldn’t load. Check that WebGL is available."
              : "The portrait couldn’t download. Check your connection and retry.",
          );
        }
      }
    }
    // Let a discarded Strict Mode mount clean up before requesting the GLB.
    queueMicrotask(() => {
      if (!controller.signal.aborted) void load();
    });
    return () => {
      controller.abort();
      scene.current?.dispose();
      scene.current = null;
      document.removeEventListener("fullscreenchange", sync);
    };
  }, [attempt, studio]);
  const ready = status === "ready";
  useEffect(() => {
    if (ready && restoreFocus.current) {
      restoreFocus.current = false;
      if (document.activeElement === document.body)
        canvas.current?.focus({ preventScroll: true });
    }
  }, [ready]);
  return (
    <div className="constellation-app">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Russel’s constellation home">
          <span className="brand-mark" aria-hidden="true">
            <span className="brand-disc" />
            <span className="brand-bars">
              <i />
              <i />
              <i />
            </span>
          </span>
          <span>
            Russel’s
            <span className="brand-subtitle">
              <span className={magnified ? styles.whenZoomed : undefined}>
                constellation · 3D portrait
              </span>
              {magnified && (
                <span className={styles.panHint}>Two fingers to pan</span>
              )}
            </span>
          </span>
        </a>
        <div className="topbar-actions">
          <a
            className="portrait-toggle"
            href="/2D"
            title="Open the 2D portrait"
          >
            2D
          </a>
          <button
            className="icon-button fullscreen-toggle"
            aria-label={full ? "Exit fullscreen" : "Enter fullscreen"}
            disabled={!canExpand}
            title={canExpand ? undefined : "Fullscreen unavailable"}
            onClick={async () => {
              try {
                if (document.fullscreenElement) await document.exitFullscreen();
                else await document.documentElement.requestFullscreen();
              } catch {
                setCanExpand(false);
              }
            }}
          >
            {full ? <Minimize size={18} /> : <Maximize size={18} />}
          </button>
        </div>
      </header>
      <main className={`universe ${styles.viewport}`} aria-label="3D portrait">
        <svg className={styles.sky} viewBox="0 0 100 100" aria-hidden="true">
          {stars}
        </svg>
        <div className={styles.stage} data-portrait-frame="">
          <canvas
            ref={canvas}
            className={styles.canvas}
            tabIndex={0}
            aria-label="Russel’s 3D portrait. Drag or use arrow keys to rotate. Scroll vertically through 30 views or horizontally to turn. Pinch, Ctrl-scroll or use plus and minus to zoom. Space toggles spin. Pan with two fingers, right or middle drag, Shift and drag, or Shift and arrow keys. Home, R or 0 resets the view."
          />
        </div>
        {ready ? (
          <>
            <div className="zoom-controls">
              <button
                className="icon-button"
                disabled={limit === "max"}
                aria-label="Zoom in"
                title="Zoom in · Ctrl + scroll"
                onClick={() => scene.current.zoom(1)}
              >
                <Plus size={18} />
              </button>
              <button
                className="icon-button"
                disabled={limit === "min"}
                aria-label="Zoom out"
                title="Zoom out · Ctrl + scroll"
                onClick={() => scene.current.zoom(-1)}
              >
                <Minus size={18} />
              </button>
              <button
                className="icon-button"
                aria-label="Reset view"
                title="Reset view · R or 0"
                onClick={(event) => {
                  scene.current.reset();
                  if (event.detail > 0) event.currentTarget.blur();
                }}
              >
                <RotateCcw size={16} />
              </button>
            </div>
            <div className={styles.footer}>
              <button
                aria-pressed={playing}
                onClick={() => {
                  scene.current.spin(!playing);
                }}
              >
                {playing ? <Pause size={16} /> : <Orbit size={17} />}
                {playing ? "Pause" : "Spin"}
              </button>
              <label className={styles.views}>
                {view ? "View " + String(view).padStart(2, "0") : "Views"}{" "}
                <ChevronDown size={15} />
                <select
                  aria-label="Portrait angle"
                  value={view ?? ""}
                  onChange={(event) => {
                    scene.current.preset(Number(event.target.value));
                  }}
                >
                  <option value="" disabled>
                    Choose a view
                  </option>
                  {angles.map((_, index) => (
                    <option key={index} value={index + 1}>
                      {angleLabel(index)}
                    </option>
                  ))}
                </select>
              </label>
              <span>
                {magnified
                  ? "Shift + drag to pan"
                  : "Scroll views · Drag freely"}
              </span>
            </div>
          </>
        ) : status === "loading" ? (
          <SceneLoading />
        ) : (
          <div className="webgl-fallback" role="alert">
            {status}
            <button
              className="portrait-toggle"
              onClick={(event) => {
                restoreFocus.current = event.detail === 0;
                setStatus("loading");
                retry((a) => a + 1);
              }}
            >
              Retry
            </button>
          </div>
        )}
      </main>
    </div>
  );
}
