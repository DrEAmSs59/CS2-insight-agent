import { useEffect, useRef } from "react";
import { readScene } from "../../utils/recordingMapAppearance.js";
import { REFERENCE_ASSETS } from "./sceneReferences.js";

// The two reference cameras have different foreground occlusion. Keep the
// surface within the visible A-site paving and in the same projection as the sky.
const floors = {
  world: "polygon(19% 81%, 43% 66.8%, 69.5% 74%, 77% 100%, 17% 100%)",
  shoulder: "polygon(48% 67%, 59% 70%, 49% 89%, 62% 89%, 62% 100%, 40% 100%, 41% 84%, 48% 75%)",
};
export function SceneSurface({ recording, reference, worldStyle }) {
  const { light, ground } = readScene(recording.weatherEffectId);
  const finish = recording.mapMaterialId;
  const wax = finish?.startsWith("waxed_reflection");
  const strong = finish === "waxed_reflection_strong";
  const desired = ground === "snow" ? "snow" : ground === "wet" ? "rain" : "default";
  const night = light === "night_storm";
  const layer = (id, filter, opacity = 1, mixBlendMode = "normal") =>
    <img className="camera-world" alt="" draggable="false"
      src={REFERENCE_ASSETS + id + "-" + reference.mode + ".webp"}
      style={{ ...worldStyle, clipPath: floors[reference.mode], filter, opacity, mixBlendMode }} />;
  const brightness = night ? (ground === "snow" ? .78 : .58) : light === "day" ? 1 : 0.85;
  return <>
    {desired !== reference.appearance && !(wax && ground === "dry" && light === "day")
      && layer(desired, "brightness(" + brightness + ") saturate(.88)")}
    {wax && (strong || light !== "day" || ground !== "dry")
      && layer("waxed_reflection", "contrast(1.3) brightness(" + (night ? .72 : 1) + ")",
        ground === "snow" ? (strong ? .43 : .19) : (strong ? .86 : .57),
        ground === "snow" || (light === "day" && ground === "dry") ? "screen" : "normal")}
  </>;
}

function drawPrecipitation(canvas, rain, snow, paused, elapsed) {
  const context = canvas.getContext("2d");
  if (!context) return;
  const { width, height } = canvas;
  let seed = 453;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const make = count => Array.from({ length: count }, () =>
    [random() * width, random() * height, random(), random() * 6.28]);
  const drops = make([0, 310, 920][rain]);
  const flakes = make([0, 160, 490][snow]);
  let frame, previous;
  function paint(now) {
    if (!paused) frame = requestAnimationFrame(paint);
    if (previous && now - previous < 33) return;
    if (previous !== undefined) elapsed.current += Math.min(60, now - previous) / 1000;
    const time = elapsed.current;
    previous = now;
    context.clearRect(0, 0, width, height);
    context.strokeStyle = "#d9ecff";
    context.fillStyle = "#fff";
    for (const [x, y, z] of drops) {
      const speed = 750 + 730 * z;
      const left = (x + time * speed * .12) % width;
      const top = (y + time * speed) % (height + 42) - 42;
      const length = (rain === "2" ? 15 : 8) + 22 * z;
      context.globalAlpha = .09 + .33 * z;
      context.lineWidth = .55 + z;
      context.beginPath();
      context.moveTo(left, top);
      context.lineTo(left + length * .12, top + length);
      context.stroke();
    }
    for (const [x, y, z, phase] of flakes) {
      const drift = snow === "2" ? 100 : 22;
      const left = (x + time * drift + Math.sin(time * 1.7 + phase) * 16 + width) % width;
      const top = (y + time * (50 + 90 * z)) % (height + 10) - 5;
      context.globalAlpha = .32 + .58 * z;
      context.beginPath();
      context.arc(left, top, .9 + 2.6 * z * z, 0, Math.PI * 2);
      context.fill();
    }
  }
  paint(performance.now());
  return () => { if (frame !== undefined) cancelAnimationFrame(frame); };
}

export function SceneWeather({ recording, reference, worldStyle, paused }) {
  const canvas = useRef(null);
  const elapsed = useRef(0);
  const { rain, snow, bolt } = readScene(recording.weatherEffectId);
  const precipitation = +rain || +snow;
  useEffect(() => {
    if (canvas.current) return drawPrecipitation(canvas.current, rain, snow, paused, elapsed);
  }, [rain, snow, paused]);
  const strong = bolt === "2";
  return <>
    {bolt !== "0" && <div className="camera-world camera-sky" aria-hidden
      style={{ ...worldStyle, maskImage: "url(" + reference.mask + ")", WebkitMaskImage: "url(" + reference.mask + ")" }}>
      <svg viewBox="0 0 1152 648" width="100%" height="100%" style={{
        animation: "mapfx-bolt " + (strong ? "4.5s" : "7s") + " ease-out infinite",
        animationPlayState: paused ? "paused" : "running",
        filter: "drop-shadow(0 0 9px #a9c9ff)", opacity: strong ? 1 : .74,
      }}>
        <g fill="none" stroke="#f1f8ff" strokeLinejoin="round">
          <path strokeWidth={strong ? 3.2 : 2} d="M617 0l-33 47 6 4-22 21 4 10-24 20 12 4-38 45 3 11-24 27 6 5-23 55"/>
          <path strokeWidth="1.1" d="M568 74l-36 7-7 11-23 6-11 14-17 5-12 18-14 6M522 157l6 14-3 7 11 22-7 14 2 8M586 44l22 15 2 11 28 12 6 9 17 6 2 9 37 16"/>
        </g>
      </svg>
    </div>}
    {!!precipitation && <canvas aria-hidden className="camera-world" width="1152" height="648" ref={canvas} style={worldStyle} />}
  </>;
}
