import { create } from "zustand";
import API from "../api/api";

export const SUPPORTED_LOCALES = ["auto", "zh", "en"];
const DEFAULT_LOCALE = "auto";
const LOCALE_CACHE_KEY = "cs2-insight.locale";

function readCachedLocale() {
  try {
    return localStorage.getItem(LOCALE_CACHE_KEY);
  } catch {
    return null;
  }
}

function cacheLocale(locale) {
  try {
    localStorage.setItem(LOCALE_CACHE_KEY, locale);
  } catch {
    // The backend config remains authoritative when storage is unavailable.
  }
}

function syncDocumentLanguage(effectiveLocale) {
  if (typeof document !== "undefined") {
    document.documentElement.lang = effectiveLocale === "zh" ? "zh-CN" : "en";
  }
}

// 解析 "auto" 为实际语言代码（zh/en）
function resolveEffectiveLocale(locale) {
  if (locale === "auto") {
    // 检测浏览器/操作系统语言
    const browserLang = navigator.language || navigator.userLanguage || "";
    return browserLang.toLowerCase().includes("zh") ? "zh" : "en";
  }
  return locale;
}

// 验证配置值是否合法（auto/zh/en）
function normalizeConfig(next) {
  return SUPPORTED_LOCALES.includes(next) ? next : DEFAULT_LOCALE;
}

// 验证实际语言代码是否合法（zh/en）
function normalizeEffective(next) {
  const resolved = resolveEffectiveLocale(next);
  return resolved === "zh" || resolved === "en" ? resolved : "zh";
}

// Interactive installs get a fresh stamp, while automatic updates leave it alone.
const INSTALL_KEY = "cs2-insight.applied-install";
function readInstallChoice() {
  const choice = globalThis.__CS2_INSTALL_LOCALE__;
  if (!choice?.id || !["zh", "en"].includes(choice.locale)) return null;
  try {
    return localStorage.getItem(INSTALL_KEY) === choice.id ? null : choice;
  } catch {
    return choice;
  }
}

let pendingInstall = readInstallChoice();
let savingInstall = null;

function acknowledgeInstall() {
  if (!pendingInstall) return;
  try {
    localStorage.setItem(INSTALL_KEY, pendingInstall.id);
  } catch {
    // Storage may be disabled in the WebView.
  }
  pendingInstall = null;
}

const initialLocale = pendingInstall?.locale ?? normalizeConfig(readCachedLocale());
const initialEffectiveLocale = normalizeEffective(initialLocale);
syncDocumentLanguage(initialEffectiveLocale);

export const useLocaleStore = create((set, get) => ({
  locale: initialLocale, // 配置值（可能是 "auto"）
  effectiveLocale: initialEffectiveLocale, // 实际使用的语言（zh/en）
  hydrated: false,
  persistenceError: null,

  // Only an explicit installer choice needs a one-time write after startup.
  hydrate: (next) => {
    const locale = pendingInstall?.locale ?? normalizeConfig(next);
    const effectiveLocale = normalizeEffective(locale);
    cacheLocale(locale);
    syncDocumentLanguage(effectiveLocale);
    set({ locale, effectiveLocale, hydrated: true, persistenceError: null });
    if (!pendingInstall || savingInstall) return savingInstall;
    if (next === locale) {
      acknowledgeInstall();
      return;
    }
    savingInstall = API.put("config", { locale })
      .then(acknowledgeInstall)
      .catch((error) => set({ persistenceError: error }))
      .finally(() => { savingInstall = null; });
    return savingInstall;
  },

  // 用户主动切换：立即更新 UI，并持久化到 cs2-insight.config.json（PUT /api/config）
  setLocale: async (next) => {
    const previous = {
      locale: get().locale,
      effectiveLocale: get().effectiveLocale,
    };
    const locale = normalizeConfig(next);
    const effectiveLocale = normalizeEffective(locale);
    cacheLocale(locale);
    syncDocumentLanguage(effectiveLocale);
    set({ locale, effectiveLocale, persistenceError: null });
    try {
      if (savingInstall) await savingInstall;
      await API.put("config", { locale });
      acknowledgeInstall();
      return locale;
    } catch (error) {
      cacheLocale(previous.locale);
      syncDocumentLanguage(previous.effectiveLocale);
      set({ ...previous, persistenceError: error });
      if (import.meta.env?.DEV) {
        console.warn("[i18n] persist locale failed:", error);
      }
      throw error;
    }
  },
}));
