import { useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Download, LoaderCircle, RefreshCw } from "lucide-react";
import API from "../api/api.js";
import { useT } from "../i18n/useT.js";

const messages = {
  checking: "record.mapFxChecking",
  invalid_path: "record.mapFxInvalidPath",
  missing: "record.mapFxMissing",
  incomplete: "record.mapFxIncomplete",
  unrecognized: "record.mapFxUnrecognized",
  ready: "record.mapFxReady",
  error: "record.mapFxError",
  update: "record.mapFxUpdateAvailable",
  preparing: "record.mapFxPreparing",
  connecting: "record.mapFxConnecting",
  downloading: "record.mapFxDownloading",
  verifying: "record.mapFxVerifying",
  extracting: "record.mapFxExtracting",
  failed: "record.mapFxFailed",
};
const busy = new Set(["preparing", "connecting", "downloading", "verifying", "extracting"]);
const actions = {
  missing: "record.mapFxDownload",
  invalid_path: "record.mapFxDownload",
  incomplete: "record.mapFxRepair",
  unrecognized: "record.mapFxRepair",
  update: "record.mapFxUpdate",
  failed: "record.mapFxRetry",
};
const problems = {
  bootstrap: "record.mapFxBootstrapFailed",
  space: "record.mapFxNoSpace",
  network: "record.mapFxNetwork",
  integrity: "record.mapFxBadChecksum",
};

export default function MapFxStatus() {
  const t = useT();
  const [state, setState] = useState({ status: "checking" });
  const start = useRef(null);
  const { status, percent } = state;
  const running = busy.has(status);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let pending = false;
    let submitting = false;
    let timer;
    let revision = 0;

    async function request(download = false) {
      if (signal.aborted || submitting || (!download && (pending || document.hidden))) return;
      const current = ++revision;
      clearTimeout(timer);
      pending = true;
      submitting = download;
      if (download) setState({ status: "preparing" });
      let delay = 10000;
      try {
        const { data } = download
          ? await API.post("config/mapfx/download", {}, { signal, timeout: 15000 })
          : await API.get("config/mapfx", { params: { check_updates: true }, signal, timeout: 15000 });
        if (signal.aborted || current !== revision) return;
        setState(Object.hasOwn(messages, data?.status) ? data : { status: "error" });
        if (busy.has(data?.status)) delay = 800;
      } catch {
        if (!signal.aborted && current === revision) setState({ status: "error" });
        delay = 2500;
      } finally {
        if (current === revision) {
          submitting = false;
          pending = false;
          if (!signal.aborted && !document.hidden) timer = setTimeout(check, delay);
        }
      }
    }

    const check = () => void request();
    start.current = () => void request(true);
    check();
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      controller.abort();
      start.current = null;
      clearTimeout(timer);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, []);

  const Icon = running || status === "checking" ? LoaderCircle
    : status === "ready" ? CheckCircle2 : actions[status] ? Download : AlertCircle;
  const text = t(problems[state.reason] || messages[status]);
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] leading-relaxed text-cs2-text-muted" aria-live="polite">
      {running || actions[status] ? (
        <button type="button" disabled={running} onClick={() => start.current?.()}
          className="inline-flex items-center gap-1.5 rounded border border-cs2-accent/40 bg-cs2-accent/10 px-2.5 py-1 font-medium text-cs2-accent hover:bg-cs2-accent/20 disabled:cursor-wait">
          {status === "failed" ? <RefreshCw size={13} /> : <Icon size={13} className={running ? "animate-spin" : ""} />}
          {running ? text : t(actions[status])}
          {running && Number.isInteger(percent) ? ` ${percent}%` : null}
        </button>
      ) : (
        <Icon size={14} className={status === "ready" ? "text-emerald-400" : status === "checking" ? "animate-spin" : ""} />
      )}
      {!running && <span className={status === "failed" ? "text-red-400" : ""}>{text}</span>}
      {state.offline && <span>{t("record.mapFxOffline")}</span>}
      {state.previous_ready && <span>{t("record.mapFxRetained")}</span>}
    </div>
  );
}
