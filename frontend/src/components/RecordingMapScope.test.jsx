import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import API from "../api/api.js";
import { useLocaleStore } from "../i18n/localeStore.js";
import { useRecordingQueue } from "../stores/recordingQueueStore.js";
import ExperimentalPovSection from "./ExperimentalPovSection.jsx";
import { MapFxProvider } from "./MapFxStatus.jsx";

vi.mock("../api/api.js", () => ({ default: { get: vi.fn() } }));
const ready = { status: "ready", scene_layers: true, dynamic_shadows_supported: true,
  sand_supported: true, soaked_supported: true };
const combo = name => screen.getByRole("combobox", { name });
const button = name => screen.getByRole("button", { name });
const click = name => fireEvent.click(button(name));
const target = name => screen.getByRole("checkbox", { name });
const toggle = name => fireEvent.click(screen.getByRole("switch", { name }));
const choose = (name, value) => fireEvent.change(combo(name), { target: { value } });
const edits = () => JSON.parse(screen.getByTestId("edits").textContent);

function Harness({ visual = false, initial = {} }) {
  const [weather, changeWeather] = useState("fx2.rain.dry.000");
  const [material, changeMaterial] = useState("waxed_reflection");
  const [overrides, changeMap] = useState(initial);
  return <MapFxProvider>
    <ExperimentalPovSection visible layout="rows" sceneOnly={visual}
      recordingMapMaterial={material} onRecordingMapMaterialChange={changeMaterial}
      recordingWeatherEffect={weather} onRecordingWeatherEffectChange={changeWeather}
      recordingMapOverrides={overrides} onRecordingMapOverridesChange={changeMap} />
    <output data-testid="edits">{JSON.stringify(overrides)}</output>
  </MapFxProvider>;
}

describe("Map-specific appearance", () => {
  beforeEach(() => {
    useLocaleStore.getState().hydrate("zh");
    API.get.mockResolvedValue({ data: ready });
  });
  afterEach(() => {
    cleanup();
    useRecordingQueue.setState({ queue: [] });
  });

  it("edits global by default, creates overrides on first change and restores inheritance", async () => {
    render(<Harness />);
    await screen.findByText("MapFX 工坊资源包已安装");
    expect(button("全局设置").getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("combobox", { name: "复制到" })).toBeNull();
    click("Mirage");
    expect(button("Mirage").getAttribute("aria-pressed")).toBe("true");
    expect(within(button("Mirage")).getByText("跟随全局")).toBeTruthy();
    expect(screen.queryByRole("switch", { name: "使用全局设置" })).toBeNull();
    expect(combo("环境光照").value).toBe("rain");
    expect(combo("环境光照").disabled).toBe(false);
    click("全局设置");
    choose("环境光照", "night_storm");
    click("Mirage");
    expect(combo("环境光照").value).toBe("night_storm");
    expect(edits()).toEqual({});

    choose("场景表面", "soaked");
    expect(edits()).toEqual({ de_mirage: {
      recording_map_material: "waxed_reflection", recording_weather_effect: "fx2.night_storm.soaked.000",
    } });
    click("全局设置");
    expect(within(button("Mirage")).getByText("单独设置")).toBeTruthy();
    expect(within(button("Nuke")).getByText("跟随全局")).toBeTruthy();
    expect(combo("场景表面").value).toBe("dry");
    choose("环境光照", "sand");
    click("Nuke");
    expect(combo("环境光照").value).toBe("sand");
    expect(edits()).not.toHaveProperty("de_nuke");
    click("Mirage");
    expect(combo("环境光照").value).toBe("night_storm");
    click("使用地图原版设置");
    expect(within(button("Mirage")).getByText("地图原版")).toBeTruthy();
    click("跟随全局设置");
    expect(within(button("Mirage")).getByText("跟随全局")).toBeTruthy();
    expect(edits()).toEqual({});
    expect(combo("环境光照").value).toBe("sand");
    click("全局设置");
    choose("环境光照", "rain");
    click("Mirage");
    expect(combo("环境光照").value).toBe("rain");
  });

  it("applies a scene to multiple compatible targets without switching the editor or linking copies", async () => {
    render(<Harness />);
    await screen.findByText("MapFX 工坊资源包已安装");
    click("Mirage");
    choose("环境光照", "night_storm");
    toggle("动态投影");
    choose("场景表面", "soaked");
    choose("降雨", "2");
    const night = { recording_map_material: "waxed_reflection", recording_weather_effect: "fx2.night_storm.soaked.200.dyn" };
    expect(edits().de_mirage).toEqual(night);
    click("批量应用");
    expect(screen.queryByRole("checkbox", { name: "Mirage" })).toBeNull();
    expect(screen.getAllByRole("checkbox")).toHaveLength(6);
    fireEvent.click(target("Dust2"));
    fireEvent.click(target("Cache"));
    expect(edits()).not.toHaveProperty("de_dust2");
    click("应用到 2 张地图");
    expect(button("Mirage").getAttribute("aria-pressed")).toBe("true");
    expect(within(button("Dust2")).getByText("单独设置")).toBeTruthy();
    expect(within(button("Cache")).getByText("单独设置")).toBeTruthy();
    expect(edits().de_dust2).toEqual(night);
    expect(edits().de_cache).toEqual(night);
    click("Dust2");
    choose("环境光照", "sand");
    expect(screen.queryByRole("switch", { name: "动态投影" })).toBeNull();
    expect(edits().de_dust2.recording_weather_effect).toBe("fx2.sand.dry.000");
    expect(edits().de_mirage).toEqual(night);
    expect(edits().de_cache).toEqual(night);
    click("全局设置");
    choose("环境光照", "night_storm");
    click("Dust2");
    click("跟随全局设置");
    expect(edits()).not.toHaveProperty("de_dust2");
    expect(combo("环境光照").value).toBe("night_storm");
  });

  it("discards cancelled selections and explicitly confirms overwriting only the requested maps", async () => {
    render(<Harness visual />);
    await screen.findByText("MapFX 工坊资源包已安装");
    click("Nuke");
    click("加强打蜡");
    expect(edits().de_nuke).toEqual({
      recording_map_material: "waxed_reflection_strong", recording_weather_effect: "fx2.rain.dry.000",
    });
    click("Ancient");
    click("扬沙");
    const before = edits();
    click("全局设置");
    click("批量应用");
    fireEvent.click(target("Ancient"));
    fireEvent.click(target("Inferno"));
    expect(button("确认覆盖并应用")).toBeTruthy();
    expect(edits()).toEqual(before);
    click("取消");
    expect(edits()).toEqual(before);
    click("批量应用");
    expect(target("Ancient").checked).toBe(false);
    expect(target("Inferno").checked).toBe(false);
    fireEvent.click(target("Nuke"));
    fireEvent.click(target("Anubis"));
    click("确认覆盖并应用");
    const globalScene = { recording_map_material: "waxed_reflection", recording_weather_effect: "fx2.rain.dry.000" };
    expect(edits()).toEqual({ de_nuke: globalScene, de_anubis: globalScene, de_ancient: before.de_ancient });
    expect(button("全局设置").getAttribute("aria-pressed")).toBe("true");
    click("夜景");
    expect(edits().de_anubis).toEqual(globalScene);
  });

  it("limits select-all to supported maps and clears the selection on a scope change", async () => {
    render(<Harness visual />);
    await screen.findByText("MapFX 工坊资源包已安装");
    click("扬沙");
    click("批量应用");
    click("全选可用地图");
    expect(button("应用到 7 张地图").disabled).toBe(false);
    expect(screen.queryByRole("checkbox", { name: "de_overpass" })).toBeNull();
    click("清空选择");
    expect(button("应用到 0 张地图").disabled).toBe(true);
    click("全选可用地图");
    click("Mirage");
    expect(screen.queryByRole("group", { name: "批量应用" })).toBeNull();
    expect(edits()).toEqual({});
  });

  it("only offers the seven scene maps, even when other maps are queued or saved", async () => {
    useRecordingQueue.setState({ queue: [
      { clipData: { map_name: "maps/DE_STUDIO.bsp" } }, { matchMeta: { map_name: "studio" } },
      { mapName: "de_port" }, {},
      { clipData: { map_name: "maps/DE_NUKE.bsp" } },
    ] });
    const original = { recording_map_material: "default", recording_weather_effect: "default" };
    render(<Harness visual initial={{ de_train: original }} />);
    await screen.findByText("MapFX 工坊资源包已安装");
    const maps = ["Dust2", "Mirage", "Inferno", "Anubis", "Ancient", "Nuke", "Cache"];
    const scope = within(screen.getByRole("group", { name: "编辑范围" }));
    expect(scope.queryByRole("combobox")).toBeNull();
    expect(scope.getAllByRole("button")).toHaveLength(maps.length + 1);
    for (const name of maps) expect(within(button(name)).getByText("跟随全局")).toBeTruthy();
    expect(button("Nuke").title).toContain("在队列中");
    expect(screen.getByText(/所有地图跟随全局/)).toBeTruthy();
    click("批量应用");
    expect(screen.getAllByRole("checkbox").map(box => box.getAttribute("aria-label"))).toEqual(maps);
    click("全选可用地图");
    click("应用到 7 张地图");
    expect(edits().de_train).toEqual(original);
    expect(screen.getByText(/已单独设置 7 张地图/)).toBeTruthy();
  });

  it("preserves hidden map settings when a supported map is edited and reset", async () => {
    const hidden = { de_overpass: {
      recording_map_material: "waxed_reflection_strong", recording_weather_effect: "default",
    } };
    render(<Harness visual initial={hidden} />);
    await screen.findByText("MapFX 工坊资源包已安装");
    click("Dust2");
    click("扬沙");
    expect(edits().de_overpass).toEqual(hidden.de_overpass);
    click("跟随全局设置");
    expect(edits()).toEqual(hidden);
  });

  it("lets users force original without a pack and does not copy unavailable effects", async () => {
    API.get.mockResolvedValue({ data: { status: "missing" } });
    render(<Harness visual />);
    await screen.findByText("场景特效和蓝绿幕暂不可用");
    click("Nuke");
    expect(button("批量应用").disabled).toBe(true);
    fireEvent.click(button("使用地图原版设置"));
    expect(edits().de_nuke).toEqual({ recording_map_material: "default", recording_weather_effect: "default" });
    expect(button("阴天").disabled).toBe(true);
  });
});
