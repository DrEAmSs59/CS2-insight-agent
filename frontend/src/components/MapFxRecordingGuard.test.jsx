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
