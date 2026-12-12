import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useLocaleStore } from "../i18n/localeStore.js";
import { desktopBridge } from "../desktop/desktopBridge.js";
import { createDesktopUpdateCheck } from "../utils/desktopUpdater.js";
import UpdateCheckModal from "./UpdateCheckModal.jsx";

vi.mock("../desktop/desktopBridge.js", () => ({
  isDesktopApp: true,
  desktopBridge: { checkForUpdate: vi.fn() },
}));

const zh = "修复录制闪退\n改进预览";
const en = "Fixed a recording crash.\nImproved the preview.";
const switchTo = (locale) => act(() => { useLocaleStore.getState().hydrate(locale); });

describe("Free release notes", () => {
  afterEach(() => switchTo("zh"));

  it("switches the open dialog without fetching a second manifest", async () => {
    desktopBridge.checkForUpdate.mockResolvedValueOnce({
      version: "2.8.5",
      body: zh,
      rawJson: { product_version: "2.8.5", notes_en: en },
      close: vi.fn(),
    });
    const status = vi.fn();
    const controller = createDesktopUpdateCheck(status);
    controller.start();
    await waitFor(() => expect(status).toHaveBeenCalledWith(expect.objectContaining({ status: "available" })));
    const info = status.mock.lastCall[0];
    switchTo("zh");
    render(<UpdateCheckModal open info={info} />);
    const notes = () => screen.getByRole("dialog").querySelector("pre").textContent;
    expect(notes()).toBe(zh);
    switchTo("en");
    expect(notes()).toBe(en);
    switchTo("zh");
    expect(notes()).toBe(zh);
    expect(desktopBridge.checkForUpdate).toHaveBeenCalledTimes(1);
    controller.defer();
  });

  it("falls back to the original notes for an older or untranslated update", () => {
    switchTo("en");
    const info = { status: "available", update_mode: "force", release_notes: zh };
    const { rerender } = render(<UpdateCheckModal open info={info} />);
    expect(screen.getByRole("dialog").querySelector("pre").textContent).toBe(zh);
    rerender(<UpdateCheckModal open info={{ ...info, release_notes_en: "  " }} />);
    expect(screen.getByRole("dialog").querySelector("pre").textContent).toBe(zh);
    rerender(<UpdateCheckModal open info={{ ...info, release_notes_en: en, status: "downloading" }} />);
    expect(screen.getByRole("dialog").querySelector("pre").textContent).toBe(en);
  });
});
