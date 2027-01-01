import { useLayoutEffect, useRef, useState } from "react";
import { AlertTriangle, LoaderCircle } from "lucide-react";
import { useT } from "../i18n/useT.js";
import { readScene } from "../utils/recordingMapAppearance.js";
import { SOLID_COLOR_RECORDING_SKYBOX_IDS, recordingSkyboxDisplayName } from "../utils/recordingSkybox.js";
import {
  checkMapQueue, groupMapScenes, hasMapEffects, mapQueuePreview, originalForConflicts, sceneLabels, sceneSummary,
} from "../utils/recordingMapQueue.js";
import { useRecordingPackCheck } from "./MapFxStatus.jsx";

function usesChroma(payload) {
  return SOLID_COLOR_RECORDING_SKYBOX_IDS.includes(payload.recording_skybox);
}

function withoutChroma(payload) {
  const copy = { ...payload };
  if (usesChroma(payload)) {
    copy.recording_skybox = "default";
  }
  return copy;
}

function selectedEffects(payload, t) {
  const labels = sceneLabels(payload, t);
  if (usesChroma(payload)) {
    labels.push(t("record.skyboxTitle") + " · " + recordingSkyboxDisplayName(payload.recording_skybox, "", t));
  }
  return labels.length ? labels : [t("record.scene.title")];
}

function MapSceneList({ items }) {
  const t = useT();
  return <ul className="mt-2 max-h-[38vh] space-y-2 overflow-y-auto text-sm">
    {groupMapScenes(items).map((row, i) => <li key={i} className="rounded-lg bg-cs2-bg-input p-3">
      <div className="flex justify-between gap-2 font-semibold">
        <span>{row.map_name === "unknown" ? t("record.mapQueue.unknown") : row.map_name}</span>
        <span className="text-xs text-cs2-text-secondary">{t("record.mapQueue.count", { count: row.count })}</span>
      </div>
      <p className="mt-1 text-xs text-cs2-text-secondary">{sceneSummary(row, t)}</p>
      {row.reasonKey && <p className="mt-1 text-xs text-cs2-amber-on-surface">{t(row.reasonKey)}</p>}
    </li>)}
  </ul>;
}

export function QueueSceneSummary({ requests, settings }) {
  const t = useT();
  if (!requests?.length || (!hasMapEffects(settings) && !Object.keys(settings.recording_map_overrides || {}).length)) return null;
  return <details className="shrink-0 border-t border-cs2-border px-6 py-2 text-sm text-cs2-text-secondary">
    <summary className="cursor-pointer hover:text-cs2-text-primary">
      {t("record.mapQueue.title", { count: requests.length })}
    </summary>
    <MapSceneList items={mapQueuePreview(requests, settings)} />
  </details>;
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
      {review.plan ? <>
        {review.plan.items.some(item => item.reasonKey) && <>
          <p className="mt-3 text-sm">{t("record.mapQueue.help")}</p>
          <MapSceneList items={review.plan.items.filter(item => item.reasonKey)} />
        </>}
        {review.plan.chromaReason && <p className="mt-2 text-sm">
          {t("record.mapQueue.chroma")} {t(review.plan.chromaReason)}
        </p>}
      </> : review.failed ? <p className="mt-3 text-sm">{t("record.mapQueue.failed")}</p> : review.reason && <>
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
        {review.reason && !review.failed && <button type="button" onClick={onOriginal}
          className="rounded-lg bg-cs2-accent px-3 py-2 text-cs2-text-on-accent hover:brightness-110">
          {t(review.plan?.items.some(row => row.reasonKey) ? "record.mapQueue.originalOnce" : "record.scene.originalOnce")}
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

  async function allow(payload, requests) {
    if (pending.current || review) return null;
    const controller = new AbortController();
    pending.current = controller;
    setReview({ payload });
    let reason, plan, failed;
    try {
      if (requests?.length) {
        plan = await checkMapQueue(payload, requests, check, usesChroma(payload), controller.signal);
        reason = plan.chromaReason || plan.items.find(item => item.reasonKey)?.reasonKey;
      } else {
        reason = await check(controller.signal, readScene(payload.recording_weather_effect));
      }
    } catch {
      reason = "record.mapFxError";
      failed = Boolean(requests?.length);
    }
    if (controller.signal.aborted) return null;
    pending.current = null;
    setReview(reason ? { payload, reason, plan, failed } : null);
    return reason ? null : { payload, plan };
  }

  function originalOnce(onOriginal) {
    const { payload, plan } = review;
    back();
    if (plan) {
      onOriginal(originalForConflicts(plan.chromaReason ? withoutChroma(payload) : payload, plan));
    } else {
      onOriginal({ payload: { ...withoutChroma(payload), recording_weather_effect: "default",
        recording_map_material: "default", ...(payload.recording_map_overrides ? { recording_map_overrides: {} } : {}) } });
    }
  }

  return {
    needsCheck: payload => Boolean(check) && (hasMapEffects(payload) ||
      Object.keys(payload.recording_map_overrides || {}).length > 0 || usesChroma(payload)),
    allow,
    prompt: onOriginal => review && <PackNotice review={review} back={back}
      onOriginal={() => originalOnce(onOriginal)} />,
  };
}
