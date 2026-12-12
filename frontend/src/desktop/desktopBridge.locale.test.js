import { afterEach, expect, it, vi } from "vitest";
import { useLocaleStore } from "../i18n/localeStore.js";
import { open } from "@tauri-apps/plugin-dialog";

vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(async () => null) }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({}) }));
afterEach(() => vi.unstubAllGlobals());

it("selects native dialog titles at open time and preserves custom titles", async () => {
  vi.stubGlobal("__TAURI_INTERNALS__", {});
  const { desktopBridge } = await import("./desktopBridge.js");
  useLocaleStore.setState({ effectiveLocale: "zh" });
  await desktopBridge.chooseDirectory();
  expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ title: "选择文件夹" }));
  useLocaleStore.setState({ effectiveLocale: "en" });
  await desktopBridge.chooseDirectory();
  expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ title: "Select a folder" }));
  await desktopBridge.chooseDemoFiles();
  expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ title: "Select CS2 demos" }));
  await desktopBridge.chooseDirectory("", "Export");
  expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ title: "Export" }));
});
