import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Download, Info, LoaderCircle, RefreshCw } from "lucide-react";
import { SOLID_COLOR_RECORDING_SKYBOX_IDS } from "../utils/recordingSkybox.js";
import API from "../api/api.js";
import { desktopBridge } from "../desktop/desktopBridge.js";
import { useT } from "../i18n/useT.js";
import { useLocaleStore } from "../i18n/localeStore.js";
import MapFxDownloadOverlay from "./MapFxDownloadOverlay.jsx";

const workshopUrl = "https://steamcommunity.com/sharedfiles/filedetails/?id=3856473030";

function openWorkshop(event) {
  if (!desktopBridge?.openExternal) return;
  event.preventDefault();
  void desktopBridge.openExternal(workshopUrl);
}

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
  steam_client: "record.mapFxSteamClient",
  steam_client_download: "record.mapFxClientDownload",
  steam_routes: "record.mapFxRoutes",
  steam_update: "record.mapFxSteamUpdate",
  connecting: "record.mapFxConnecting",
  steam_config: "record.mapFxSteamConfig",
  steam_user: "record.mapFxSteamUser",
  retrying: "record.mapFxRetrying",
  downloading: "record.mapFxDownloading",
  verifying: "record.mapFxVerifying",
  extracting: "record.mapFxExtracting",
  failed: "record.mapFxFailed",
};
const busy = new Set([
  "preparing", "steam_client", "steam_client_download", "steam_routes", "steam_update", "connecting", "steam_config", "steam_user",
  "downloading", "retrying", "verifying", "extracting",
]);
const actions = {
  missing: "record.mapFxDownload",
  invalid_path: "record.mapFxDownload",
  incomplete: "record.mapFxRepair",
  unrecognized: "record.mapFxRepair",
  update: "record.mapFxUpdate",
  failed: "record.mapFxRetry",
};
const problems = {
  mainland: "record.mapFxMainlandFailed",
  bootstrap: "record.mapFxBootstrapFailed",
  space: "record.mapFxNoSpace",
  network: "record.mapFxNetwork",
  signin: "record.mapFxSignInFailed",
  client_queue: "record.mapFxClientTimeout",
  updater: "record.mapFxUpdaterFailed",
  integrity: "record.mapFxBadChecksum",
};

const MapFxContext = createContext(null);

function supportsDynamicShadows(state) {
  return state?.status === "ready" && state.dynamic_shadows_supported === true;
}

function supportsSoaked(state) {
  return state?.status === "ready" && state.soaked_supported === true;
}

function supportsSand(state) {
  return state?.status === "ready" && state.sand_supported === true;
}

// App views share the provider. Standalone layout previews have no live pack state.
export function useMapFxAccess() {
  const state = useContext(MapFxContext)?.state;
  const status = state?.status;
  const locked = status != null && status !== "ready";
  return {
    locked, showNotice: locked && status !== "checking" && !busy.has(status),
    dynamicShadowsSupported: supportsDynamicShadows(state),
    sandSupported: supportsSand(state),
    soakedSupported: supportsSoaked(state),
    soakedUnavailable: status === "ready" && !supportsSoaked(state),
  };
}

export function useRecordingPackCheck() {
  return useContext(MapFxContext)?.checkRecording;
}

export function useMapFxSkybox(onChange) {
  const { locked } = useMapFxAccess();
  return {
    locked,
    select(value) {
      if (!locked || !SOLID_COLOR_RECORDING_SKYBOX_IDS.includes(value)) onChange?.(value);
    },
  };
}

// The settings panel and playback dialog share a single job and a single polling timer.
// Keep the provider mounted above the page so changing or unmounting a panel cannot release the lock.
export function MapFxProvider({ children }) {
  const t = useT();
  const [state, setState] = useState({ status: "checking" });
  const [views, setViews] = useState(0);
  const [modal, setModal] = useState(false);
  const start = useRef(null);
  const outdatedManifest = useRef(null);
  const refresh = useRef(null);
  const resolveStatus = useCallback(data => {
    if (!Object.hasOwn(messages, data?.status)) throw new Error("Unknown MapFX status");
    // A network outage cannot make a known outdated manifest usable.
    if (data.status === "update") outdatedManifest.current = data.manifest;
    if (data.status === "ready" && !data.offline) outdatedManifest.current = null;
    const stale = data.scene_layers === false ||
      (data.offline && data.manifest && data.manifest === outdatedManifest.current);
    return data.status === "ready" && stale ? { ...data, status: "update" } : data;
  }, []);
  const checkRecording = useCallback(async (signal, scene) => {
    // Visual settings may not have mounted the scene panel yet.
    const result = refresh.current
      ? await refresh.current()
      : resolveStatus((await API.get("config/mapfx", {
        params: { check_updates: true }, signal, timeout: 15000,
      })).data);
    // A mixed queue must see one consistent resource snapshot.
    const checkScene = selected => {
      if (result?.status !== "ready") return messages[result?.status] || messages.error;
      if (selected.light === "sand" && !supportsSand(result)) return "record.scene.sandUnavailable";
      if (selected.ground === "soaked" && !supportsSoaked(result)) return "record.scene.soakedUnavailable";
      return selected.dynamicShadows && !supportsDynamicShadows(result) ? "record.scene.dynamicUnavailable" : null;
    };
    return Array.isArray(scene) ? scene.map(checkScene) : checkScene(scene);
  }, [resolveStatus]);
  const watch = useCallback(() => {
    setViews(n => n + 1);
    return () => setViews(n => n - 1);
  }, []);
  const enabled = views > 0 || modal;

  useEffect(() => {
    if (!enabled) {
      setState({ status: "checking" });
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    let pending = false;
    let submitting = false;
    let active = false;
    let timer;
    let revision = 0;
    let failures = 0;

    async function request(download = false, recording = false) {
      if (signal.aborted || submitting || (download ? active : !recording && (pending || document.hidden))) return;
      const current = ++revision;
      clearTimeout(timer);
      pending = true;
      submitting = download;
      if (download) {
        active = true;
        failures = 0;
        setModal(true);
        setState({ status: "preparing" });
      }
      let delay = 10000;
      try {
        const { data } = download
          ? await API.post("config/mapfx/download", {}, {
            params: { locale: useLocaleStore.getState().effectiveLocale }, signal, timeout: 15000,
          })
          : await API.get("config/mapfx", { params: { check_updates: true }, signal, timeout: 15000 });
        if (signal.aborted || current !== revision) return;
        const result = resolveStatus(data);
        failures = 0;
        if (busy.has(data.status)) {
          active = true;
          setModal(true);
          delay = 800;
        } else if (active) {
          active = false;
          if (data.status === "ready" || data.status === "update") setModal(false);
          else if (data.status !== "failed") {
            setState({ status: "failed", reason: "network" });
            return;
          }
        } else if (data.status !== "failed") {
          setModal(false);
        }
        setState(result);
        return result;
      } catch {
        if (signal.aborted || current !== revision) return;
        delay = 2500;
        if (active) {
          // A lost response to POST may still have started the job. Only poll, never re-submit.
          if (++failures >= 3) {
            active = false;
            setState({ status: "failed", reason: "network" });
          }
        } else {
          setState(old => old.status === "failed" ? old : { status: "error" });
        }
      } finally {
        if (current === revision) {
          submitting = false;
          pending = false;
          if (!signal.aborted && !document.hidden) timer = setTimeout(check, delay);
        }
      }
    }

    const check = () => void request();
    refresh.current = () => request(false, true);
    start.current = () => void request(true);
    check();
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      controller.abort();
      refresh.current = null;
      start.current = null;
      clearTimeout(timer);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [enabled, resolveStatus]);

  const begin = () => start.current?.();
  return (
    <MapFxContext.Provider value={{ watch, state, start: begin, checkRecording }}>
      {children}
      {modal && <MapFxDownloadOverlay state={state} text={t(problems[state.reason] || messages[state.status])}
        onRetry={begin} onReturn={() => setModal(false)} />}
    </MapFxContext.Provider>
  );
}

export default function MapFxStatus() {
  // Standalone recording previews do not mount the main application shell.
  const context = useContext(MapFxContext);
  return context ? <MapFxRow /> : <MapFxProvider><MapFxRow /></MapFxProvider>;
}

function MapFxRow() {
  const t = useT();
  const { watch, state, start } = useContext(MapFxContext);
  useEffect(watch, [watch]);
  const { status, percent } = state;
  const running = busy.has(status);
  const { showNotice } = useMapFxAccess();
  const Icon = running || status === "checking" ? LoaderCircle
    : status === "ready" ? CheckCircle2 : actions[status] ? Download : AlertCircle;
  const text = t(problems[state.reason] || messages[status]);
  return (
    <div className="mapfx-status mt-1.5 flex w-full min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5 text-xs leading-5 text-cs2-text-secondary" aria-live="polite">
      {running || actions[status] ? (
        <button type="button" disabled={running} onClick={start}
          className="inline-flex min-h-7 items-center gap-1.5 rounded border border-cs2-accent/40 bg-cs2-accent/10 px-2.5 py-1 font-medium text-cs2-accent hover:bg-cs2-accent/20 disabled:cursor-wait">
          {status === "failed" ? <RefreshCw size={14} /> : <Icon size={14} className={running ? "animate-spin" : ""} />}
          {running ? text : t(actions[status])}
          {running && Number.isInteger(state.elapsed) && state.elapsed >= 5 ? ` · ${state.elapsed}s` : null}
          {running && state.attempt > 1 && status !== "retrying" ? ` · ${t("record.mapFxAttempt", { count: state.attempt })}` : null}
          {running && Number.isInteger(percent) ? ` ${percent}%` : null}
        </button>
      ) : (
        <Icon size={14} className={status === "ready" ? "text-emerald-400" : status === "checking" ? "animate-spin" : ""} />
      )}
      {!running && <span className={status === "failed" ? "text-red-400" : ""}>{text}</span>}
      {status === "failed" && ["signin", "mainland", "network", "bootstrap", "updater"].includes(state.reason) && (
        <a href={workshopUrl} onClick={openWorkshop} target="_blank" rel="noreferrer"
          className="text-cs2-accent underline underline-offset-2">
          {t("record.mapFxOpenWorkshop")}
        </a>
      )}
      {showNotice && (
        <span className="text-cs2-amber-on-surface">{t("record.scene.packLocked")}</span>
      )}
      {state.offline && <span>{t("record.mapFxOffline")}</span>}
      {state.previous_ready && <span>{t("record.mapFxRetained")}</span>}
      {actions[status] && (
        <span className="flex basis-full items-start gap-1.5 text-[13px] leading-5">
          <Info aria-hidden="true" size={15} className="mt-0.5 shrink-0 text-cs2-accent" />
          {t("record.mapFxSteamHint")}
        </span>
      )}
    </div>
  );
}
