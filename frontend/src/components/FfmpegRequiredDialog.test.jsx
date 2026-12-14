import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import FfmpegRequiredDialog from "./FfmpegRequiredDialog.jsx";
import { useLocaleStore } from "../i18n/localeStore.js";

const bridge = vi.hoisted(() => ({ openExternal: vi.fn(async () => {}) }));
vi.mock("../desktop/desktopBridge.js", () => ({ desktopBridge: bridge }));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  bridge.openExternal = vi.fn(async () => {});
});

const downloads = [
  ["zh", "下载地址", "https://ciacut.cc"],
  ["en", "Get FrameMeld FFmpeg V0.1.5 on GitHub", "https://github.com/LiTA8341/FrameMeld/releases/tag/V0.1.5"],
];

describe("FfmpegRequiredDialog download pages", () => {
  it.each(downloads)("opens %s in the desktop browser without leaving the dialog", (locale, label, url) => {
    useLocaleStore.getState().hydrate(locale);
    const onGoSettings = vi.fn();
    render(<FfmpegRequiredDialog message="FFmpeg not configured" onGoSettings={onGoSettings} />);
    fireEvent.click(screen.getByRole("button", { name: label }));
    expect(bridge.openExternal).toHaveBeenCalledWith(url);
    expect(onGoSettings).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it.each(downloads)("opens %s in a new browser tab on the web frontend", (locale, label, url) => {
    useLocaleStore.getState().hydrate(locale);
    bridge.openExternal = undefined;
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    render(<FfmpegRequiredDialog message="FFmpeg not configured" />);
    fireEvent.click(screen.getByRole("button", { name: label }));
    expect(open).toHaveBeenCalledWith(url, "_blank", "noopener,noreferrer");
  });
});
