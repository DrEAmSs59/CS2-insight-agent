import { afterEach, beforeEach, expect, test, vi } from "vitest";

const put = vi.hoisted(() => vi.fn());
vi.mock("../../api/api", () => ({ default: { put } }));

async function start() {
  vi.resetModules();
  return (await import("../localeStore.js")).useLocaleStore;
}

beforeEach(() => {
  localStorage.clear();
  put.mockReset().mockResolvedValue({});
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test.each([["en", "zh-CN"], ["zh", "en-US"]])(
  "installer %s wins before startup and survives config hydration on %s",
  async (locale, system) => {
    vi.spyOn(navigator, "language", "get").mockReturnValue(system);
    vi.stubGlobal("__CS2_INSTALL_LOCALE__", { id: "choice-1", locale });
    localStorage.setItem("cs2-insight.locale", system.slice(0, 2));
    const store = await start();
    expect(store.getState().effectiveLocale).toBe(locale);
    expect(document.documentElement.lang).toBe(locale === "zh" ? "zh-CN" : "en");
    expect(put).not.toHaveBeenCalled();
    const first = store.getState().hydrate("auto");
    await store.getState().hydrate("auto");
    await first;
    expect(put).toHaveBeenCalledExactlyOnceWith("config", { locale });
    expect((await start()).getState().locale).toBe(locale);
    await store.getState().setLocale("auto");
    expect((await start()).getState().effectiveLocale).toBe(system.slice(0, 2));
    vi.stubGlobal("__CS2_INSTALL_LOCALE__", { id: "choice-2", locale });
    expect((await start()).getState().locale).toBe(locale);
  },
);

test("retry an unsaved choice after restart, skip redundant writes", async () => {
  vi.stubGlobal("__CS2_INSTALL_LOCALE__", { id: "choice-3", locale: "en" });
  put.mockRejectedValueOnce(new Error("offline"));
  const store = await start();
  await store.getState().hydrate("zh");
  expect(store.getState().locale).toBe("en");
  const next = await start();
  expect(next.getState().locale).toBe("en");
  await next.getState().hydrate("en");
  expect(put).toHaveBeenCalledTimes(1);
  await next.getState().setLocale("zh");
  expect((await start()).getState().locale).toBe("zh");
});
