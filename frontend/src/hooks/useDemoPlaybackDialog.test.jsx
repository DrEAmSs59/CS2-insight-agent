import { MapFxProvider } from "../components/MapFxStatus.jsx";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import API from "../api/api.js";
import { TextEncoder } from "node:util";
globalThis.TextEncoder ||= TextEncoder;
vi.mock("../api/api.js", () => ({ default: { post: vi.fn(), get: vi.fn() } }));

vi.mock("../utils/playDemoInCs2.js", () => ({
  getDemoPlaybackPreflight: vi.fn(),
  getDemoPlaybackStatus: vi.fn(),
  playDemoErrorLabel: vi.fn((error) => error?.message || "error"),
  playDemoInCs2: vi.fn(),
}));

vi.mock("./usePlayDemoToast.jsx", () => ({
  usePlayDemoToast: () => ({
    showPlayToast: vi.fn(),
    PlayDemoToast: () => null,
  }),
}));

import { useLocaleStore } from "../i18n/localeStore.js";
import { getDemoPlaybackPreflight, getDemoPlaybackStatus, playDemoInCs2 } from "../utils/playDemoInCs2.js";
import { useDemoPlaybackDialog } from "./useDemoPlaybackDialog.jsx";

function Harness() {
  const { requestPlayDemo, DemoPlaybackUi } = useDemoPlaybackDialog();
  return (
    <>
      <button type="button" onClick={() => void requestPlayDemo({ id: 7, label: "match.dem" })}>open</button>
      <DemoPlaybackUi />
    </>
  );
}

describe("useDemoPlaybackDialog restoration monitor", () => {
  beforeEach(() => {
    useLocaleStore.getState().hydrate("zh");
    getDemoPlaybackPreflight.mockReset();
    getDemoPlaybackStatus.mockReset();
    playDemoInCs2.mockReset();
    API.post.mockReset();
    API.get.mockReset();
  });

  it("hides the radar for one launch and resets the preview for the next demo", async () => {
    getDemoPlaybackPreflight.mockResolvedValue({ cs2_path_configured: true });
    playDemoInCs2.mockResolvedValue({ ok: true });
    render(<Harness />);
    const open = screen.getByRole("button", { name: "open" });
    fireEvent.click(open);
    const radar = await screen.findByRole("switch", { name: "显示雷达" });
    expect(radar.checked).toBe(true);
    expect(screen.getByTestId("advanced-preview-radar")).toBeTruthy();
    fireEvent.click(radar);
    expect(screen.queryByTestId("advanced-preview-radar")).toBeNull();
    expect(screen.getByText("雷达关")).toBeTruthy();
    fireEvent.click(screen.getByTestId("demo-play-advanced-option"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(playDemoInCs2.mock.calls[0][0].advancedPlayback.radar_mode).toBe(-1);
    fireEvent.click(open);
    expect((await screen.findByRole("switch", { name: "显示雷达" })).checked).toBe(true);
    fireEvent.click(screen.getByTestId("demo-play-advanced-option"));
    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledTimes(2));
    expect(playDemoInCs2.mock.calls[1][0].advancedPlayback.radar_mode).toBe(0);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows the player-alias entry and launches without aliases unless enabled", async () => {
    getDemoPlaybackPreflight.mockResolvedValue({ cs2_path_configured: true });
    playDemoInCs2.mockResolvedValue({ ok: true });
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    const launchButton = await screen.findByRole("button", { name: /启动高级播放 Demo/ });
    expect(screen.getByText("自定义玩家昵称")).toBeTruthy();
    expect(screen.getByRole("switch", { name: "启用改名" }).checked).toBe(false);
    fireEvent.click(launchButton);
    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledTimes(1));
    expect(playDemoInCs2.mock.calls[0][0].advancedPlayback).not.toHaveProperty("player_aliases");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(API.post).not.toHaveBeenCalled();
  });

  it("launches advanced playback directly from the preview and opens factual restoration", async () => {
    const customSkyboxId = `custom:${"b".repeat(32)}`;
    getDemoPlaybackPreflight.mockResolvedValue({
      cs2_path_configured: true,
      cs2_running: false,
      playback_active: false,
      recording_skybox: "cartoon3",
      recording_map_material: "waxed_reflection",
      skyboxes: [{
        id: customSkyboxId,
        display_name: "测试星空",
        source: "custom",
        available: true,
      }],
    });
    playDemoInCs2.mockResolvedValue({ session_id: "session-7", pov_hud_enabled: true });
    getDemoPlaybackStatus.mockResolvedValue({
      found: true,
      session_id: "session-7",
      state: "completed",
      restore: {
        verified: true,
        gameinfo_restored: true,
        pov_vpk_removed: true,
        verification_mode: "strict",
        byte_verified: true,
        expected_gameinfo_sha256: "a".repeat(64),
        actual_gameinfo_sha256: "a".repeat(64),
      },
    });

    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    await screen.findByRole("button", { name: /启动高级播放 Demo/ });
    const skyboxSelect = screen.getByRole("combobox", { name: "高级播放天空盒" });
    const materialSelect = screen.getByRole("combobox", { name: "地面反光" });
    expect(screen.queryByRole("combobox", { name: "按键显示方式" })).toBeNull();
    expect(skyboxSelect.value).toBe("cartoon3");
    expect(materialSelect.value).toBe("default");
    fireEvent.change(skyboxSelect, { target: { value: customSkyboxId } });
    fireEvent.click(screen.getByRole("button", { name: /启动高级播放 Demo/ }));

    await screen.findByText("POV 文件已按备份完整恢复");
    expect(playDemoInCs2).toHaveBeenCalledWith(expect.objectContaining({
      id: 7,
      advancedPlayback: expect.objectContaining({
        enabled: true,
        skybox_id: customSkyboxId,
        map_material_id: "default",
      }),
    }));
    const playbackOptions = playDemoInCs2.mock.calls[0][0].advancedPlayback;
    expect(playbackOptions).not.toHaveProperty("input_hud_enabled");
    expect(playbackOptions).not.toHaveProperty("input_hud_display_mode");
    await waitFor(() => expect(getDemoPlaybackStatus).toHaveBeenCalledWith("session-7"));
  });

  it("starts with original map material even when the recording preset uses rain", async () => {
    getDemoPlaybackPreflight.mockResolvedValue({
      cs2_path_configured: true,
      cs2_running: false,
      playback_active: false,
      recording_skybox: "cartoon3",
      recording_map_material: "rain_puddles",
      skyboxes: [],
    });
    playDemoInCs2.mockResolvedValue({});

    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    await screen.findByRole("button", { name: /启动高级播放 Demo/ });

    const skyboxSelect = screen.getByRole("combobox", { name: "高级播放天空盒" });
    expect(skyboxSelect.value).toBe("cartoon3");
    expect(skyboxSelect.disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: /启动高级播放 Demo/ }));

    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledWith(expect.objectContaining({
      advancedPlayback: expect.objectContaining({
        skybox_id: "cartoon3",
        map_material_id: "default",
        weather_effect_id: "default",
      }),
    })));
  });
  it("keeps the sand choice and blocks advanced playback while pack support is unavailable", async () => {
    getDemoPlaybackPreflight.mockResolvedValue({ cs2_path_configured: true });
    playDemoInCs2.mockResolvedValue({ ok: true });
    let supported = true;
    API.get.mockImplementation(async url => ({ data: url === "config/mapfx"
      ? { status: "ready", scene_layers: true, sand_supported: supported } : {} }));
    render(<MapFxProvider><Harness /></MapFxProvider>);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    await screen.findByText("MapFX 工坊资源包已安装");
    const launch = screen.getByTestId("demo-play-advanced-option");
    const light = screen.getByRole("combobox", { name: "环境光照" });
    fireEvent.change(light, { target: { value: "sand" } });
    expect(screen.getByRole("option", { name: "扬沙默认（随地图调整）" }).selected).toBe(true);
    expect(launch.disabled).toBe(false);
    supported = false;
    fireEvent.focus(window);
    await screen.findByText(/不支持扬沙/);
    expect(launch.disabled).toBe(true);
    expect(light.value).toBe("sand");
    supported = true;
    fireEvent.focus(window);
    await waitFor(() => expect(launch.disabled).toBe(false));
    fireEvent.click(launch);
    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledOnce());
    expect(playDemoInCs2.mock.calls[0][0].advancedPlayback.weather_effect_id).toBe("fx2.sand.dry.000");
  });

  it("keeps night lighting when a pack change requires switching off dynamic shadows", async () => {
    getDemoPlaybackPreflight.mockResolvedValue({ cs2_path_configured: true });
    playDemoInCs2.mockResolvedValue({ ok: true });
    let supported = true;
    API.get.mockImplementation(async url => ({ data: url === "config/mapfx"
      ? { status: "ready", scene_layers: true, dynamic_shadows_supported: supported } : {} }));
    render(<MapFxProvider><Harness /></MapFxProvider>);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    await screen.findByText("MapFX 工坊资源包已安装");
    const launch = screen.getByTestId("demo-play-advanced-option");
    expect(screen.queryByRole("switch", { name: "动态投影" })).toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "环境光照" }), { target: { value: "night_storm" } });
    const toggle = screen.getByRole("switch", { name: "动态投影" });
    expect(toggle.checked).toBe(false);
    fireEvent.click(toggle);
    expect(toggle.checked).toBe(true);
    expect(launch.disabled).toBe(false);
    supported = false;
    fireEvent.focus(window);
    await screen.findByText(/不支持动态投影/);
    expect(launch.disabled).toBe(true);
    expect(toggle.disabled).toBe(false);
    fireEvent.click(toggle);
    fireEvent.click(launch);
    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledOnce());
    expect(playDemoInCs2.mock.calls[0][0].advancedPlayback.weather_effect_id).toBe("fx2.night_storm.dry.000");
  });

  it.each([
    ["maps/DE_NUKE.vpk", "night_storm", "soaked", "waxed_reflection"],
    ["de_dust2", "rain", "wet", "default"],
    ["de_train", "day", "dry", "default"],
  ])("prefills the map profile or inherited scene for %s and keeps edits temporary", async (map, light, ground, finish) => {
    const overrides = {
      de_nuke: { recording_map_material: "waxed_reflection", recording_weather_effect: "fx2.night_storm.soaked.100.dyn" },
      de_train: { recording_map_material: "default", recording_weather_effect: "default" },
    };
    getDemoPlaybackPreflight.mockResolvedValue({ cs2_path_configured: true, map_name: map,
      recording_map_overrides: overrides, recording_weather_effect: "fx2.rain.wet.100" });
    API.get.mockImplementation(async url => ({ data: url === "config/mapfx"
      ? { status: "ready", scene_layers: true, soaked_supported: true, dynamic_shadows_supported: true } : {} }));
    playDemoInCs2.mockResolvedValue({ ok: true });
    render(<MapFxProvider><Harness /></MapFxProvider>);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    await screen.findByText("MapFX 工坊资源包已安装");
    expect(getDemoPlaybackPreflight).toHaveBeenCalledWith({ id: 7, path: null });
    const lighting = screen.getByRole("combobox", { name: "环境光照" });
    expect(lighting.value).toBe(light);
    expect(lighting.disabled).toBe(map === "de_train");
    expect(screen.getByRole("combobox", { name: "场景表面" }).value).toBe(ground);
    expect(screen.getByRole("combobox", { name: "地面反光" }).value).toBe(finish);
    if (light === "night_storm") {
      const toggle = screen.getByRole("switch", { name: "动态投影" });
      expect(toggle.checked).toBe(true);
      fireEvent.click(toggle);
    }
    fireEvent.click(screen.getByTestId("demo-play-advanced-option"));
    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledOnce());
    expect(playDemoInCs2.mock.calls[0][0].advancedPlayback.weather_effect_id).toBe(
      light === "day" ? "default" : "fx2." + light + "." + ground + ".100");
    expect(overrides.de_nuke.recording_weather_effect).toBe("fx2.night_storm.soaked.100.dyn");
  });

  it("blocks incompatible inherited playback effects until the user chooses original", async () => {
    getDemoPlaybackPreflight.mockResolvedValue({ cs2_path_configured: true, map_name: "de_train",
      recording_map_overrides: { de_nuke: { recording_map_material: "default", recording_weather_effect: "default" } },
      recording_map_material: "waxed_reflection", recording_weather_effect: "fx2.rain.dry.000" });
    API.get.mockImplementation(async url => ({ data: url === "config/mapfx"
      ? { status: "ready", scene_layers: true } : {} }));
    playDemoInCs2.mockResolvedValue({ ok: true });
    render(<MapFxProvider><Harness /></MapFxProvider>);
    fireEvent.click(screen.getByRole("button", { name: "open" }));
    await screen.findByText("MapFX 工坊资源包已安装");
    expect(screen.getByText(/de_train 暂不支持/)).toBeTruthy();
    const launch = screen.getByTestId("demo-play-advanced-option");
    expect(launch.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "恢复原版" }));
    expect(launch.disabled).toBe(false);
    fireEvent.click(launch);
    await waitFor(() => expect(playDemoInCs2).toHaveBeenCalledOnce());
    expect(playDemoInCs2.mock.calls[0][0].advancedPlayback).toMatchObject({
      map_material_id: "default", weather_effect_id: "default",
    });
  });

});
