import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { useLocaleStore } from "../i18n/localeStore.js";
import { desktopBridge } from "../desktop/desktopBridge.js";
import SettingsPage from "./SettingsPage.jsx";

vi.mock("../api/api", () => ({
  default: { get: vi.fn(async () => ({ data: {} })) },
}));
vi.mock("../desktop/desktopBridge.js", () => ({
  desktopBridge: { openExternal: vi.fn(async () => {}), getVersion: async () => "2.8.6" },
}));
vi.mock("../context/AppShellContext", () => {
  const shell = { refreshConfigBackupStatus: vi.fn() };
  return { useAppShell: () => shell };
});

afterEach(() => vi.unstubAllGlobals());

test("About switches the website and support options together without loading domestic QR codes in English", async () => {
  vi.stubGlobal("__APP_VERSION__", "dev");
  useLocaleStore.getState().hydrate("en");
  const { container } = render(
    <MemoryRouter initialEntries={["/settings?tab=about"]}>
      <SettingsPage />
    </MemoryRouter>,
  );
  const link = await screen.findByRole("link", { name: "Patreon" });
  expect(link.getAttribute("href")).toBe("https://www.patreon.com/CS2insightagent");
  fireEvent.click(link);
  expect(desktopBridge.openExternal).toHaveBeenCalledWith(link.href);
  expect(container.textContent).not.toMatch(/WeChat|Alipay|ciacut\.cc/);
  expect(container.querySelector('img[src$="wx.jpg"], img[src$="ali.jpg"]')).toBeNull();
  const site = () => within(screen.getByTestId("settings-official-website"));
  fireEvent.click(site().getByRole("button", { name: "Open" }));
  expect(desktopBridge.openExternal).toHaveBeenLastCalledWith("https://ciacut.win");

  act(() => useLocaleStore.getState().hydrate("zh"));
  expect(screen.queryByText("Patreon")).toBeNull();
  expect(screen.getByAltText("微信支付").src).toMatch(/asset\/wx\.jpg$/);
  expect(screen.getByAltText("支付宝").src).toMatch(/asset\/ali\.jpg$/);
  fireEvent.click(site().getByRole("button", { name: "打开" }));
  expect(desktopBridge.openExternal).toHaveBeenLastCalledWith("https://ciacut.cc");
});
