/** @vitest-environment jsdom */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import LiteCutExportSettingsDialog from "./LiteCutExportSettingsDialog.jsx";
import { useLocaleStore } from "../../../i18n/localeStore.js";

describe("LiteCutExportSettingsDialog", () => {
  it("opens the export settings as a centered modal", () => {
    render(
      <LiteCutExportSettingsDialog open onClose={vi.fn()}>
        <div>export settings content</div>
      </LiteCutExportSettingsDialog>,
    );

    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText("export settings content")).toBeTruthy();
  });

  it.each([["zh", "关闭导出设置"], ["en", "Close export settings"]])("closes from the header action and Escape in %s", (locale, label) => {
    useLocaleStore.setState({ effectiveLocale: locale });
    const onClose = vi.fn();
    render(
      <LiteCutExportSettingsDialog open onClose={onClose}>
        <div>content</div>
      </LiteCutExportSettingsDialog>,
    );

    fireEvent.click(screen.getByRole("button", { name: label }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
