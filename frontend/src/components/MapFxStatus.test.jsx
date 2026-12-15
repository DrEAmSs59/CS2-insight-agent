import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import API from "../api/api.js";
import { useLocaleStore } from "../i18n/localeStore.js";
import MapFxStatus from "./MapFxStatus.jsx";

vi.mock("../api/api.js", () => ({ default: { get: vi.fn(), post: vi.fn() } }));

describe("Workshop pack detection", () => {
  beforeEach(() => {
    API.get.mockReset();
    API.post.mockReset();
    useLocaleStore.getState().hydrate("zh");
  });

  afterEach(() => {
    vi.useRealTimers();
    useLocaleStore.getState().hydrate("zh");
  });

  it("reports the local files without guessing subscription state, then rechecks on focus", async () => {
    API.get.mockResolvedValueOnce({ data: { status: "missing" } })
      .mockResolvedValueOnce({ data: { status: "ready" } });
    const { unmount } = render(<MapFxStatus />);
    expect(await screen.findByText("未检测到本地 MapFX 工坊资源包")).toBeTruthy();
    expect(screen.getByRole("button", { name: "下载地图特效资源包" })).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(API.get).toHaveBeenCalledWith("config/mapfx", expect.objectContaining({ signal: expect.anything() }));
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(screen.getByText("MapFX 工坊资源包已安装")).toBeTruthy();
    unmount();
    expect(API.get.mock.calls[1][1].signal.aborted).toBe(true);
    window.dispatchEvent(new Event("focus"));
    expect(API.get).toHaveBeenCalledTimes(2);
  });

  it("polls only while mounted and never overlaps a pending request", async () => {
    vi.useFakeTimers();
    useLocaleStore.getState().hydrate("en");
    API.get.mockResolvedValueOnce({ data: { status: "incomplete" } })
      .mockReturnValueOnce(new Promise(() => {}));
    const { unmount } = render(<MapFxStatus />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("MapFX Workshop pack files are incomplete")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
    window.dispatchEvent(new Event("focus"));
    expect(API.get).toHaveBeenCalledTimes(2);
    unmount();
    expect(API.get.mock.calls[1][1].signal.aborted).toBe(true);
  });

  it("starts a single anonymous installation and polls actual progress", async () => {
    vi.useFakeTimers();
    API.get.mockResolvedValueOnce({ data: { status: "missing" } })
      .mockResolvedValueOnce({ data: { status: "verifying", percent: 42 } })
      .mockResolvedValueOnce({ data: { status: "ready" } });
    API.post.mockResolvedValueOnce({ data: { status: "connecting" } });
    render(<MapFxStatus />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "下载地图特效资源包" })));
    expect(API.post).toHaveBeenCalledWith("config/mapfx/download", {}, expect.anything());
    expect(screen.getByRole("button").disabled).toBe(true);
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByRole("button").textContent).toContain("42%");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByText("MapFX 工坊资源包已安装")).toBeTruthy();
    expect(API.post).toHaveBeenCalledTimes(1);
  });

  it("fails closed on unknown API results", async () => {
    API.get.mockResolvedValue({ data: { status: "unknown" } });
    render(<MapFxStatus />);
    expect(await screen.findByText("暂时无法检测 MapFX 工坊资源包")).toBeTruthy();
  });
});
