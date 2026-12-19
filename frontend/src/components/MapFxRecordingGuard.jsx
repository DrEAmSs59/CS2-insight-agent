import { useLayoutEffect, useRef, useState } from "react";
import { AlertTriangle, LoaderCircle } from "lucide-react";
import { useT } from "../i18n/useT.js";
import { readScene } from "../utils/recordingMapAppearance.js";
import { SOLID_COLOR_RECORDING_SKYBOX_IDS, recordingSkyboxDisplayName } from "../utils/recordingSkybox.js";
import { useRecordingPackCheck } from "./MapFxStatus.jsx";

function usesChroma(payload) {
  return SOLID_COLOR_RECORDING_SKYBOX_IDS.includes(payload.recording_skybox);
}

function withoutEffects(payload) {
  const copy = { ...payload, recording_weather_effect: "default", recording_map_material: "default" };
  if (usesChroma(payload)) {
    copy.recording_skybox = "default";
  }
  return copy;
}

function selectedEffects(payload, t) {
  const scene = readScene(payload.recording_weather_effect);
  const labels = [];
  function add(key, value, category = key) {
    labels.push(t(`record.scene.${key}`) + " · " + t(`record.scene.${category}.${value}`));
  }
  if (scene.light !== "day") add("light", scene.light);
  if (scene.ground !== "dry") add("ground", scene.ground);
  if (payload.recording_map_material !== "default") add("finish", payload.recording_map_material);
  for (const key of ["rain", "snow", "bolt"]) {
    if (scene[key] !== "0") add(key, scene[key], "level");
  }
  if (usesChroma(payload)) {
    labels.push(t("record.skyboxTitle") + " · " + recordingSkyboxDisplayName(payload.recording_skybox, "", t));
  }
  return labels.length ? labels : [t("record.scene.title")];
}

function PackNotice({ review, back, onOriginal }) {
  const dialog = useRef(null);
  const t = useT();
  useLayoutEffect(() => {
    const node = dialog.current;
    if (node.showModal) node.showModal();
    else node.open = true;
    return () => node.close?.();
  }, []);
  const title = t(review.reason ? "record.scene.blockedTitle" : "record.mapFxChecking");
  return (
    <dialog ref={dialog} aria-label={title} aria-modal="true"
      onCancel={event => { event.preventDefault(); back(); }}
      className="mapfx-overlay m-auto w-[min(29rem,92vw)] rounded-xl border border-cs2-border bg-cs2-bg-card p-5 text-cs2-text-primary shadow-xl">
      <h3 className="flex items-center gap-2 text-base font-semibold">
        {review.reason ? <AlertTriangle size={19} className="text-cs2-accent" /> :
          <LoaderCircle size={19} className="animate-spin text-cs2-accent" />}
        {title}
      </h3>
      {review.reason && <>
        <p className="mt-3 text-sm">{t(review.reason)}</p>
        <p className="mt-2 text-sm leading-relaxed text-cs2-text-secondary">{t("record.scene.blockedHelp")}</p>
        <ul className="mt-3 flex flex-wrap gap-2">
          {selectedEffects(review.payload, t).map(label => (
            <li key={label} className="rounded bg-cs2-bg-input px-2 py-1 text-xs">{label}</li>
          ))}
        </ul>
      </>}
      <div className="mt-5 flex flex-wrap justify-end gap-2 text-sm font-medium">
        <button type="button" onClick={back} className="rounded-lg border border-cs2-border px-3 py-2 hover:bg-cs2-bg-hover">
          {t("record.scene.back")}
        </button>
        {review.reason && <button type="button" onClick={onOriginal}
          className="rounded-lg bg-cs2-accent px-3 py-2 text-cs2-text-on-accent hover:brightness-110">
          {t("record.scene.originalOnce")}
        </button>}
      </div>
    </dialog>
  );
}

// Check the outgoing settings, even if the scene panel was never opened.
export function useMapFxRecordingGuard(open) {
  const check = useRecordingPackCheck();
  const [review, setReview] = useState(null);
  const pending = useRef(null);
  useLayoutEffect(() => {
    if (!open) setReview(null);
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [open]);

  function back() {
    pending.current?.abort();
    pending.current = null;
    setReview(null);
  }

  async function allow(payload) {
    if (pending.current || review) return false;
    const controller = new AbortController();
    pending.current = controller;
    setReview({ payload });
    let reason;
    try {
      reason = await check(controller.signal);
    } catch {
      reason = "record.mapFxError";
    }
    if (controller.signal.aborted) return false;
    pending.current = null;
    setReview(reason ? { payload, reason } : null);
    return !reason;
  }

  return {
    needsCheck: payload => Boolean(check) && (payload.recording_weather_effect !== "default" ||
      payload.recording_map_material !== "default" || usesChroma(payload)),
    allow,
    withoutEffects,
    prompt: onOriginal => review && <PackNotice review={review} back={back}
      onOriginal={() => { back(); onOriginal(); }} />,
  };
}
