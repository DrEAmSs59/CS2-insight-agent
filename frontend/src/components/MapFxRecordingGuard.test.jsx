import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import API from "../api/api.js";
import { useLocaleStore } from "../i18n/localeStore.js";
import { MapFxProvider } from "./MapFxStatus.jsx";
import RecordWarmupModal from "./RecordWarmupModal.jsx";

vi.mock("../api/api.js", () => ({ default: { get: vi.fn(), post: vi.fn() } }));

let pack;
const start = () => fireEvent.click(screen.getByRole("button", { name: "开始录制" }));
const blocked = () => screen.findByRole("dialog", { name: "本次录制有特效无法使用" });
function show(props = {}) {
  const confirm = vi.fn(), save = vi.fn().mockResolvedValue({ ok: true });
  const view = render(<MapFxProvider><RecordWarmupModal open onConfirm={confirm} onClose={vi.fn()}
    onSaveSettings={save} {...props} /></MapFxProvider>);
  return { ...view, confirm, save };
}

beforeEach(() => {
  useLocaleStore.getState().hydrate("zh");
  pack = { status: "missing" };
  API.get.mockReset().mockImplementation(async url => ({ data: url === "config/mapfx" ? await pack : {} }));
});

it("blocks saved Mirage rain, preserves the preset, and only drops pack effects for this run", async () => {
  const { confirm, save } = show({ recordingWeatherEffect: "fx2.day.dry.100", recordingSkybox: "cartoon1" });
  await screen.findByText("未检测到本地 MapFX 工坊资源包");
  expect(screen.getByRole("combobox", { name: "降雨" }).disabled).toBe(true);
  start();
  const dialog = await blocked();
  expect(within(dialog).getByText("降雨 · 普通")).toBeTruthy();
  expect(confirm).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByText("返回设置"));
  expect(screen.getByRole("combobox", { name: "降雨" }).value).toBe("1");
  start();
  fireEvent.click(within(await blocked()).getByText("仅本次用原版录制"));
  expect(confirm).toHaveBeenCalledOnce();
  expect(confirm.mock.calls[0][0]).toMatchObject({ recording_weather_effect: "default",
    recording_map_material: "default", recording_skybox: "cartoon1" });
  expect(save).not.toHaveBeenCalled();
});

it("allows default and ordinary skyboxes without waiting for Steam", async () => {
  pack = new Promise(() => {});
  const { confirm } = show({ recordingSkybox: "cartoon3" });
  start();
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(confirm.mock.calls[0][0].recording_skybox).toBe("cartoon3");
});

it("checks the current version again, and allows retry after an update", async () => {
  pack = { status: "ready", scene_layers: true };
  const { confirm, save } = show({ recordingWeatherEffect: "fx2.night_storm.wet.202",
    recordingMapMaterial: "waxed_reflection_strong", recordingSkybox: "chroma_green" });
  await screen.findByText("MapFX 工坊资源包已安装");
  pack = { status: "update", scene_layers: true };
  start();
  const dialog = await blocked();
  expect(dialog.textContent).toContain("工坊资源包有更新");
  expect(dialog.textContent).toContain("地面反光 · 加强打蜡");
  expect(dialog.textContent).toContain("绿色");
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByText("返回设置"));
  pack = { status: "ready", scene_layers: true };
  start();
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(confirm.mock.calls[0][0]).toMatchObject({ recording_weather_effect: "fx2.night_storm.wet.202",
    recording_map_material: "waxed_reflection_strong", recording_skybox: "chroma_green" });
  expect(save).toHaveBeenCalledOnce();
});

it.each([{status: "ready", scene_layers: false}, {status: "failed"}, {status: "incomplete"},
  {status: "unrecognized"}, {status: "error"}])("does not let solid colors through with %j", async data => {
  pack = data;
  const { confirm } = show({ recordingSkybox: "chroma_blue" });
  start();
  const dialog = await blocked();
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByText("仅本次用原版录制"));
  expect(confirm.mock.calls[0][0].recording_skybox).toBe("default");
});

it("does not start a recording after cancellation of a pending check", async () => {
  const { confirm, save } = show({ recordingMapMaterial: "waxed_reflection" });
  await screen.findByText("未检测到本地 MapFX 工坊资源包");
  let resolve;
  pack = new Promise(done => { resolve = done; });
  start();
  fireEvent.click(screen.getByText("返回设置"));
  await act(async () => resolve({ status: "ready", scene_layers: true }));
  expect(confirm).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
});

it.each([
  ["fx2.night_storm.soaked.021.dyn", "soaked_supported", "场景表面 · 全景湿润", "不支持全景湿润"],
  ["fx2.sand.dry.000", "sand_supported", "环境光照 · 扬沙", "不支持扬沙"],
])("rechecks support for %s and leaves incompatible saved presets intact", async (weather, flag, label, warning) => {
  pack = { status: "ready", scene_layers: true, dynamic_shadows_supported: true, [flag]: true };
  const { confirm, save } = show({ recordingWeatherEffect: weather });
  await screen.findByText("MapFX 工坊资源包已安装");
  pack = { ...pack, [flag]: false };
  start();
  const dialog = await blocked();
  expect(within(dialog).getByText(label)).toBeTruthy();
  expect(dialog.textContent).toContain(warning);
  expect(confirm).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByText("返回设置"));
  pack = { ...pack, [flag]: true };
  start();
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(confirm.mock.calls[0][0].recording_weather_effect).toBe(weather);
});

it("preserves a custom sky and reflection when switching to sand", async () => {
  pack = { status: "ready", scene_layers: true, sand_supported: true };
  const { confirm } = show({ recordingSkybox: "cartoon3", recordingMapMaterial: "waxed_reflection", recordingWeatherEffect: "rain" });
  await screen.findByText("MapFX 工坊资源包已安装");
  fireEvent.change(screen.getByRole("combobox", { name: "环境光照" }), { target: { value: "sand" } });
  expect(screen.getByRole("option", { name: "扬沙默认（随地图调整）" }).selected).toBe(false);
  expect(screen.getByRole("combobox", { name: "录制天空盒" }).value).toBe("cartoon3");
  start();
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(confirm.mock.calls[0][0]).toMatchObject({ recording_weather_effect: "fx2.sand.dry.000",
    recording_skybox: "cartoon3", recording_map_material: "waxed_reflection" });
});

const originalScene = { recording_weather_effect: "default", recording_map_material: "default" };
const sceneRequests = (...maps) => maps.map((map_name, index) => ({
  request_id: "task-" + index, demo: { map_name, demo_filename: index + ".dem" },
}));
function mockQueueReview(rows) {
  API.post.mockResolvedValueOnce({ data: { items: rows.map((row, i) => ({
    ...originalScene, request_id: "task-" + i, reason: null, reason_code: null, ...row,
  })) } });
}

it("offers original scenes only for the affected tasks, never saving the temporary decision", async () => {
  pack = { status: "ready", scene_layers: true, sand_supported: true };
  const queueTargets = sceneRequests("de_dust2", "de_train", "de_train", "de_mirage");
  const rain = "fx2.rain.dry.000";
  const overrides = { de_mirage: { ...originalScene, recording_weather_effect: "fx2.sand.dry.000" } };
  const rows = queueTargets.map(({ demo: { map_name } }) => ({ map_name,
    recording_weather_effect: overrides[map_name]?.recording_weather_effect || rain,
    reason_code: map_name === "de_train" ? "unsupported_weather" : null,
  }));
  const { confirm, save } = show({ queueTargets, recordingWeatherEffect: rain, recordingMapOverrides: overrides,
    recordingSkybox: "cartoon1" });
  await screen.findByText("MapFX 工坊资源包已安装");
  mockQueueReview(rows);
  start();
  const prompt = await blocked();
  expect(within(prompt).getByText("de_train")).toBeTruthy();
  expect(prompt.textContent).toContain("2 条");
  expect(prompt.textContent).toContain("当前地图不支持所选光照或天气");
  expect(prompt.textContent).not.toContain("de_dust2");
  fireEvent.click(within(prompt).getByText("返回设置"));
  expect(confirm).not.toHaveBeenCalled();
  mockQueueReview(rows);
  start();
  fireEvent.click(within(await blocked()).getByText("仅不兼容的任务本次用原版"));
  expect(save).not.toHaveBeenCalled();
  const [payload, plan] = confirm.mock.calls[0];
  expect(payload.recording_map_overrides).toEqual({ ...overrides, de_train: originalScene });
  expect(payload.recording_weather_effect).toBe(rain);
  expect(payload.recording_skybox).toBe("cartoon1");
  expect(plan.items.map(item => !!item.fallback)).toEqual([false, true, true, false]);
  // A retry checks the unchanged draft and current resources.
  mockQueueReview(rows);
  start();
  await blocked();
  expect(API.post).toHaveBeenLastCalledWith("recording/mapfx/preflight",
    { requests: queueTargets, weather: { id: rain }, map_material: { id: "default" }, map_overrides: overrides },
    expect.anything());
});

it.each([
  ["zh", "开始录制", "本次录制有特效无法使用", "请更新资源包或换用已验证的场景", "仅不兼容的任务本次用原版"],
  ["en", "Start Recording", "Some effects are unavailable for this recording", "Update MapFX or choose a verified scene", "Use originals once for affected tasks"],
])("blocks unconfirmed scenes even with a ready pack and localizes the reason in %s", async (locale, action, title, warning, fallback) => {
  useLocaleStore.getState().hydrate(locale);
  pack = { status: "ready", scene_layers: true, sand_supported: true };
  const sand = "fx2.sand.dry.000";
  const queueTargets = sceneRequests("de_dust2", "de_mirage", "de_dust2");
  const { confirm, save } = show({ queueTargets, recordingWeatherEffect: sand });
  mockQueueReview(queueTargets.map(({ demo: { map_name } }) => ({
    map_name, recording_weather_effect: sand,
    ...(map_name === "de_dust2" && { reason_code: "unconfirmed_scene", reason: "此地图的场景组合尚未通过验证。" }),
  })));
  fireEvent.click(screen.getByRole("button", { name: action }));
  const prompt = await screen.findByRole("dialog", { name: title });
  expect(prompt.textContent).toContain(warning);
  expect(within(prompt).getByText("de_dust2")).toBeTruthy();
  expect(prompt.textContent).not.toContain("de_mirage");
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(within(prompt).getByRole("button", { name: fallback }));
  expect(confirm).toHaveBeenCalledOnce();
  const [payload, plan] = confirm.mock.calls[0];
  expect(payload.recording_weather_effect).toBe(sand);
  expect(payload.recording_map_overrides).toEqual({ de_dust2: originalScene });
  expect(plan.items.map(item => !!item.fallback)).toEqual([true, false, true]);
  expect(save).not.toHaveBeenCalled();
});

it("retains an explicit original even when a global effect is unavailable and uses actual Demo headers", async () => {
  pack = { status: "missing" };
  const queueTargets = sceneRequests("unknown");
  const { confirm, save } = show({ queueTargets, recordingWeatherEffect: "fx2.sand.dry.000",
    recordingMapOverrides: { de_train: originalScene } });
  await screen.findByText("未检测到本地 MapFX 工坊资源包");
  mockQueueReview([{ map_name: "de_train" }]);
  start();
  await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledOnce();
  expect(confirm.mock.calls[0][1].requests[0].demo.map_name).toBe("de_train");
  expect(queueTargets[0].demo.map_name).toBe("unknown");
  expect(confirm.mock.calls[0][0].recording_map_overrides).toEqual({ de_train: originalScene });
});

it("does not offer blind fallback when the response is incomplete", async () => {
  pack = { status: "ready", scene_layers: true };
  const { confirm, save } = show({ queueTargets: sceneRequests("de_dust2"), recordingWeatherEffect: "rain" });
  mockQueueReview([]);
  start();
  const prompt = await blocked();
  expect(prompt.textContent).toContain("未能完成逐图检查");
  expect(within(prompt).getAllByRole("button")).toHaveLength(1);
  expect(confirm).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
});
