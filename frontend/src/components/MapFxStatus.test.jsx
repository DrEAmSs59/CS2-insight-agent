import { act, fireEvent, render as mount, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import API from "../api/api.js";
import { useLocaleStore } from "../i18n/localeStore.js";
import RecordingSkyboxControl from "./RecordingSkyboxControl.jsx";
import MapAppearanceControls from "./MapAppearanceControls.jsx";
import MapFxStatus, { MapFxProvider } from "./MapFxStatus.jsx";

vi.mock("../api/api.js", () => ({ default: { get: vi.fn(), post: vi.fn() } }));

function render(children) {
  return mount(children, { wrapper: MapFxProvider });
}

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

  it.each([
    { status: "missing" }, { status: "update", scene_layers: true },
    { status: "ready", scene_layers: false }, { status: "unrecognized" },
    { status: "incomplete" }, { status: "failed", previous_ready: true },
    { status: "invalid_path" }, { status: "error" },
  ])("locks both editors and only pack-dependent skyboxes for %j", async data => {
    API.get.mockResolvedValue({ data });
    const weather = vi.fn(), finish = vi.fn(), sky = vi.fn();
    const props = { weather: "fx2.night_storm.dry.000", material: "waxed_reflection", skybox: "chroma_blue",
      onMaterialChange: finish, onWeatherChange: weather, onSkyboxChange: sky };
    const resources = ["chroma_blue", "chroma_green", "cartoon1"].map(id => ({ id, available: true, source: "builtin" }));
    render(<><MapFxStatus /><MapAppearanceControls {...props} /><MapAppearanceControls {...props} visual />
      <RecordingSkyboxControl resources={resources} onRecordingSkyboxChange={sky} /></>);
    await screen.findByText("场景特效和蓝绿幕暂不可用");
    if (data.scene_layers === false) expect(screen.getByRole("button", { name: "更新资源包" })).toBeTruthy();
    const fields = document.querySelectorAll(".mapfx-fields select, .mapfx-strip button");
    expect(fields.length).toBe(24);
    expect([...fields].every(field => field.disabled)).toBe(true);
    fireEvent.change(fields[0], { target: { value: "rain" } });
    fireEvent.click(fields[6]);
    const select = document.querySelector('option[value="chroma_blue"]').closest("select");
    for (const opt of select.options) expect(opt.disabled).toBe(opt.value.startsWith("chroma_"));
    fireEvent.change(select, { target: { value: "chroma_green" } });
    expect(sky).not.toHaveBeenCalled();
    fireEvent.change(select, { target: { value: "cartoon1" } });
    expect(sky).toHaveBeenCalledWith("cartoon1");
    expect(weather).not.toHaveBeenCalled();
    expect(finish).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "恢复原版" })[0]);
    for (const callback of [weather, finish, sky]) expect(callback).toHaveBeenLastCalledWith("default");
  });

  it("unlocks after installation and relocks on version change without overwriting settings", async () => {
    API.get.mockResolvedValueOnce({ data: { status: "missing" } })
      .mockResolvedValueOnce({ data: { status: "ready", scene_layers: true } })
      .mockResolvedValueOnce({ data: { status: "update", scene_layers: true } });
    const weather = vi.fn(), sky = vi.fn();
    render(<><MapFxStatus /><MapAppearanceControls weather="fx2.rain.wet.000" material="default"
      skybox="cartoon1" onSkyboxChange={sky} onWeatherChange={weather} /></>);
    const rain = screen.getByRole("combobox", { name: "降雨" });
    expect(rain.disabled).toBe(true);
    await screen.findByText("未检测到本地 MapFX 工坊资源包");
    fireEvent.click(screen.getByRole("button", { name: "恢复原版" }));
    expect(sky).not.toHaveBeenCalled();
    weather.mockClear();
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(rain.disabled).toBe(false);
    fireEvent.change(rain, { target: { value: "1" } });
    expect(weather).toHaveBeenCalledWith("fx2.rain.wet.100");
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(rain.disabled).toBe(true);
    expect(weather).toHaveBeenCalledTimes(1);
  });

  it("keeps a known outdated pack locked offline but permits a replacement with scene layers", async () => {
    API.get.mockResolvedValueOnce({ data: { status: "update", manifest: "101", scene_layers: true } })
      .mockResolvedValueOnce({ data: { status: "ready", offline: true, manifest: "101", scene_layers: true } })
      .mockResolvedValueOnce({ data: { status: "ready", offline: true, manifest: "102", scene_layers: true } });
    render(<><MapFxStatus /><MapAppearanceControls weather="default" material="default" onWeatherChange={vi.fn()} /></>);
    const light = screen.getByRole("combobox", { name: "环境光照" });
    await screen.findByText("工坊资源包有更新");
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(light.disabled).toBe(true);
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(light.disabled).toBe(false);
  });

  it("reports the local files without guessing subscription state, then rechecks on focus", async () => {
    API.get.mockResolvedValueOnce({ data: { status: "missing" } })
      .mockResolvedValueOnce({ data: { status: "ready" } });
    const { unmount } = render(<MapFxStatus />);
    expect(await screen.findByText("未检测到本地 MapFX 工坊资源包")).toBeTruthy();
    expect(screen.getByRole("button", { name: "下载地图特效资源包" })).toBeTruthy();
    expect(screen.getByText("建议提前打开 Steam 并登录，下载期间请保持在线。")).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(API.get).toHaveBeenCalledWith("config/mapfx", expect.objectContaining({ signal: expect.anything() }));
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(screen.getByText("MapFX 工坊资源包已安装")).toBeTruthy();
    expect(screen.queryByText("建议提前打开 Steam 并登录，下载期间请保持在线。")).toBeNull();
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
    expect(screen.getByText("We recommend signing in to Steam before downloading and staying online until the download finishes.")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
    window.dispatchEvent(new Event("focus"));
    expect(API.get).toHaveBeenCalledTimes(2);
    unmount();
    expect(API.get.mock.calls[1][1].signal.aborted).toBe(true);
  });

  it.each(["update", "unrecognized", "failed"])("shows Steam advice for %s", async status => {
    API.get.mockResolvedValue({ data: { status } });
    render(<MapFxStatus />);
    expect(await screen.findByText(/建议提前打开 Steam/)).toBeTruthy();
  });

  it("starts a single installation and polls actual progress", async () => {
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

  it("reports the desktop Steam queue and allows retry after a timeout", async () => {
    vi.useFakeTimers();
    API.get.mockResolvedValueOnce({ data: { status: "steam_client" } })
      .mockResolvedValueOnce({ data: { status: "steam_client_download", elapsed: 17 } })
      .mockResolvedValueOnce({ data: { status: "failed", reason: "client_queue" } });
    const { unmount } = render(<MapFxStatus />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("button").textContent).toContain("正在请求 Steam 客户端下载");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByRole("button").textContent).toContain("Steam 客户端正在排队或下载地图特效… · 17s");
    expect(screen.getByRole("button").disabled).toBe(true);
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(within(screen.getByRole("dialog")).getByRole("alert").textContent).toContain("请检查 Steam 下载队列");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "返回" }));
    expect(screen.getByRole("button").disabled).toBe(false);
    unmount();
  });

  it("shows updater, login, config and Workshop progress separately", async () => {
    vi.useFakeTimers();
    API.get.mockResolvedValueOnce({ data: { status: "steam_update", percent: 38 } })
      .mockResolvedValueOnce({ data: { status: "steam_config", elapsed: 12 } })
      .mockResolvedValueOnce({ data: { status: "steam_user", attempt: 2 } })
      .mockResolvedValueOnce({ data: { status: "downloading" } })
      .mockResolvedValueOnce({ data: { status: "failed", reason: "signin" } });
    const { unmount } = render(<MapFxStatus />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("button").textContent).toContain("正在更新 SteamCMD… 38%");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByRole("button").textContent).toContain("获取 Steam 配置… · 12s");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByRole("button").textContent).toContain("Steam 匿名会话信息… · 第 2 次尝试");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByRole("button").textContent).toContain("正在下载地图特效");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "返回" }));
    expect(screen.getByRole("link").href).toBe("https://steamcommunity.com/sharedfiles/filedetails/?id=3856473030");
    expect(screen.getByRole("button").disabled).toBe(false);
    unmount();
  });

  it.each(["zh", "en"])("captures the effective %s locale and blocks shortcuts until the job finishes", async language => {
    vi.useFakeTimers();
    useLocaleStore.setState({ locale: "auto", effectiveLocale: language });
    API.get.mockResolvedValueOnce({ data: { status: "missing" } })
      .mockResolvedValueOnce({ data: { status: "extracting", percent: 73 } })
      .mockResolvedValueOnce({ data: { status: "ready" } });
    API.post.mockResolvedValueOnce({ data: { status: "downloading", elapsed: 8 } });
    const shortcut = vi.fn();
    document.addEventListener("keydown", shortcut);
    const { container, rerender, unmount } = render(<><MapFxStatus /><MapFxStatus /></>);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(API.get).toHaveBeenCalledTimes(1);
    await act(async () => fireEvent.click(screen.getAllByRole("button")[0]));
    expect(API.post).toHaveBeenCalledWith("config/mapfx/download", {}, expect.objectContaining({ params: { locale: language } }));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(screen.getByRole("progressbar").hasAttribute("aria-valuenow")).toBe(false);
    expect(container.inert).toBe(true);
    expect(document.body.style.overflow).toBe("hidden");
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.keyDown(document, { key: "A", ctrlKey: true });
    expect(shortcut).not.toHaveBeenCalled();
    rerender(<div>other view</div>);
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("73");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(container.inert).toBeFalsy();
    expect(document.body.style.overflow).not.toBe("hidden");
    fireEvent.keyDown(document, { key: "A" });
    expect(shortcut).toHaveBeenCalledTimes(1);
    document.removeEventListener("keydown", shortcut);
    unmount();
  });

  it("keeps the modal through a retry and releases after a verified result", async () => {
    vi.useFakeTimers();
    API.get.mockResolvedValueOnce({ data: { status: "missing" } })
      .mockResolvedValueOnce({ data: { status: "failed", reason: "mainland" } })
      .mockResolvedValueOnce({ data: { status: "ready" } });
    API.post.mockResolvedValue({ data: { status: "steam_routes" } });
    const { unmount } = render(<MapFxStatus />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => fireEvent.click(screen.getByRole("button")));
    const dialog = screen.getByRole("dialog");
    expect(dialog.textContent).toContain("正在检测中国大陆下载节点");
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(within(dialog).getByRole("alert").textContent).toContain("中国大陆下载节点暂时不可用");
    await act(async () => fireEvent.click(within(dialog).getByRole("button", { name: "重试下载" })));
    expect(API.post).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("dialog")).toBe(dialog);
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(screen.queryByRole("dialog")).toBeNull();
    unmount();
  });

  it("recovers a missing POST reply without a duplicate transfer and allows exit on repeated errors", async () => {
    vi.useFakeTimers();
    API.get.mockResolvedValueOnce({ data: { status: "missing" } }).mockRejectedValue(new Error("network"));
    API.post.mockRejectedValueOnce(new Error("timeout"));
    const { unmount } = render(<MapFxStatus />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    await act(async () => fireEvent.click(screen.getByRole("button")));
    expect(screen.getByRole("progressbar")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(API.post).toHaveBeenCalledTimes(1);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "返回" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    unmount();
  });

  it("fails closed on unknown API results", async () => {
    API.get.mockResolvedValue({ data: { status: "unknown" } });
    render(<MapFxStatus />);
    expect(await screen.findByText("暂时无法检测 MapFX 工坊资源包")).toBeTruthy();
  });
});
