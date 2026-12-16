import { useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { AlertCircle } from "lucide-react";
import { useT } from "../i18n/useT.js";
import Cs2LoadingAnimation from "./Cs2LoadingAnimation.jsx";
import "./MapFxDownloadOverlay.css";

export default function MapFxDownloadOverlay({ state, text, onRetry, onReturn }) {
  const t = useT();
  const ref = useRef(null);
  const failed = state.status === "failed";
  const percent = Number.isInteger(state.percent) ? Math.min(100, Math.max(0, state.percent)) : null;

  useLayoutEffect(() => {
    const dialog = ref.current;
    const focus = document.activeElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    // Native modal dialogs sit above other dialogs and make the page behind them inert.
    if (dialog.showModal) dialog.showModal();
    else dialog.open = true;
    const siblings = [...document.body.children].filter(node => node !== dialog);
    const previous = siblings.map(node => [node, node.inert]);
    for (const node of siblings) node.inert = true;
    const guard = event => {
      event.stopImmediatePropagation();
      if (event.key === "Tab" && dialog.querySelector("button")) return;
      if (dialog.contains(event.target) && event.target.closest?.("button") &&
          (event.key === "Enter" || event.key === " ")) return;
      event.preventDefault();
    };
    window.addEventListener("keydown", guard, true);
    window.addEventListener("keyup", guard, true);
    return () => {
      window.removeEventListener("keydown", guard, true);
      window.removeEventListener("keyup", guard, true);
      dialog.close?.();
      for (const [node, inert] of previous) node.inert = inert;
      document.body.style.overflow = overflow;
      if (focus?.isConnected) focus.focus?.({ preventScroll: true });
    };
  }, []);

  useLayoutEffect(() => {
    const dialog = ref.current;
    (dialog.querySelector("button") || dialog).focus({ preventScroll: true });
  }, [failed]);

  const title = t(failed ? "record.mapFxFailed" : "record.mapFxDownload");
  return createPortal(
    <dialog ref={ref} aria-modal="true" aria-label={title} tabIndex={-1}
      onCancel={event => event.preventDefault()}
      className="mapfx-overlay m-auto w-[min(28rem,90vw)] rounded-2xl border border-cs2-border bg-cs2-bg-card p-0 text-cs2-text-primary shadow-2xl outline-none">
      <div className="flex flex-col items-center gap-4 px-8 py-7 text-center">
        {failed ? <AlertCircle className="h-10 w-10 text-red-400" /> : <Cs2LoadingAnimation />}
        <h2 className="text-lg font-semibold">{title}</h2>
        <div className="w-full space-y-3">
          <div role={failed ? "alert" : "status"} className="text-sm leading-relaxed text-cs2-text-secondary">{text}</div>
          {!failed && (
            <div role="progressbar" aria-label={text} aria-valuemin={0} aria-valuemax={100}
              aria-valuenow={percent ?? undefined} className="h-1.5 overflow-hidden rounded-full bg-cs2-border">
              <div className={`h-full rounded-full bg-cs2-accent ${percent == null ? "mapfx-wait" : "transition-[width]"}`}
                style={percent == null ? undefined : { width: `${percent}%` }} />
            </div>
          )}
        </div>
        {failed ? (
          <div className="flex gap-3">
            <button type="button" onClick={onRetry} className="rounded-lg bg-cs2-accent px-4 py-2 text-sm font-medium text-cs2-bg-dark">
              {t("record.mapFxRetry")}
            </button>
            <button type="button" onClick={onReturn} className="rounded-lg border border-cs2-border px-4 py-2 text-sm">
              {t("record.mapFxBack")}
            </button>
          </div>
        ) : (
          <div className="flex gap-3 text-xs tabular-nums text-cs2-text-muted">
            {percent != null && <span>{percent}%</span>}
            {state.attempt > 1 && <span>{t("record.mapFxAttempt", { count: state.attempt })}</span>}
            {Number.isInteger(state.elapsed) && <span>{t("record.mapFxStageTime", { seconds: state.elapsed })}</span>}
            {percent == null && !Number.isInteger(state.elapsed) && <span>{t("record.mapFxWait")}</span>}
          </div>
        )}
      </div>
    </dialog>,
    document.body,
  );
}
