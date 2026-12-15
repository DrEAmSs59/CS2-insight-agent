import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useLocaleStore } from "../i18n/localeStore.js";
import DemoPlayOptionsModal from "./DemoPlayOptionsModal.jsx";

vi.mock("../api/api.js", () => ({ default: { get: vi.fn().mockResolvedValue({ data: { status: "ready" } }) } }));

describe("DemoPlayOptionsModal", () => {
  beforeEach(() => {
    useLocaleStore.getState().hydrate("zh");
  });

  it("previews the in-game layout and offers advanced playback after preflight", async () => {
    const onPlayAdvanced = vi.fn();
    const onRecordingSkyboxChange = vi.fn();
    const onRecordingMapMaterialChange = vi.fn();
    const onRecordingWeatherEffectChange = vi.fn();
    const customSkyboxId = `custom:${"a".repeat(32)}`;
    render(
      <DemoPlayOptionsModal
        open
        demoLabel="match.dem"
        recordingSkybox="cartoon3"
        recordingMapMaterial="waxed_reflection"
        skyboxResources={[{
          id: customSkyboxId,
          display_name: "我的黄昏",
          source: "custom",
          available: true,
        }]}
        onRecordingSkyboxChange={onRecordingSkyboxChange}
        onRecordingMapMaterialChange={onRecordingMapMaterialChange}
        onRecordingWeatherEffectChange={onRecordingWeatherEffectChange}
        onPlayAdvanced={onPlayAdvanced}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText("游戏内 INSIGHT UI 预览")).toBeTruthy();
    expect(screen.getByTestId("advanced-playback-hud-preview")).toBeTruthy();
    expect(screen.getByText("标题条开")).toBeTruthy();
    expect(screen.getByText("隐藏 HUD")).toBeTruthy();
    expect(screen.getByText("己方")).toBeTruthy();
    expect(screen.getByText("对方")).toBeTruthy();
    expect(screen.getByText("上一局")).toBeTruthy();
    expect(screen.getByText("选择回合 ▾")).toBeTruthy();
    expect(screen.getByText("下一局")).toBeTruthy();
    expect(screen.getByText("共 24 回合")).toBeTruthy();
    expect(screen.getByText("跟随回合开")).toBeTruthy();
    expect(screen.getByText("原生 DemoUI · 进度与播放控制")).toBeTruthy();
    expect(screen.getAllByTestId("advanced-preview-player-row")).toHaveLength(10);
    expect(screen.getByText("自定义玩家昵称")).toBeTruthy();
    expect(screen.getByRole("switch", { name: "启用改名" }).checked).toBe(false);
    expect(screen.getByText("只修改本次播放 / 录制副本；原 Demo、Steam 身份和数据归属不变。")).toBeTruthy();
    expect(screen.queryByText("仅对本次录制时生效")).toBeNull();
    expect(screen.getByText("键鼠")).toBeTruthy();
    expect(screen.getByText("底部中央")).toBeTruthy();
    expect(screen.getByText("小地图下")).toBeTruthy();
    expect(screen.getByText("武器HUD上")).toBeTruthy();
    expect(screen.queryByText("键鼠开")).toBeNull();
    expect(screen.queryByText("内置按键 + 键鼠可视化")).toBeNull();
    expect(screen.queryByRole("combobox", { name: "按键显示方式" })).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
    expect(screen.queryByText("虚拟按键音")).toBeNull();
    const skyboxSelect = screen.getByRole("combobox", { name: "高级播放天空盒" });
    expect(skyboxSelect.value).toBe("cartoon3");
    expect(Array.from(skyboxSelect.options)
      .map(({ value }) => value)
      .filter((value) => value.startsWith("cartoon")))
      .toEqual([
        "cartoon",
        "cartoon1",
        "cartoon2",
        "cartoon3",
        "cartoon4",
        "cartoon5",
        "cartoon6",
        "cartoon7",
        "cartoon8",
        "cartoon9",
        "cartoon10",
      ]);
    const skyboxGroups = Array.from(skyboxSelect.querySelectorAll("optgroup"));
    expect(skyboxGroups.map(({ label }) => label)).toEqual([
      "纯色天空盒",
      "Insight 内置天空盒",
      "我的天空盒",
    ]);
    expect(Array.from(skyboxGroups[0].querySelectorAll("option")).map((option) => ({
      value: option.value,
      label: option.textContent,
    }))).toEqual([
      { value: "chroma_blue", label: "蓝色" },
      { value: "chroma_green", label: "绿色" },
    ]);
    expect(screen.getByTestId("demo-play-skybox-preview").getAttribute("src"))
      .toBe("/skyboxes/cartoon3.webp");
    fireEvent.change(skyboxSelect, { target: { value: customSkyboxId } });
    expect(onRecordingSkyboxChange).toHaveBeenCalledWith(customSkyboxId);
    expect(await screen.findByText("MapFX 工坊资源包已安装")).toBeTruthy();
    const materialSelect = screen.getByRole("combobox", { name: "高级播放地图材质" });
    expect(materialSelect.value).toBe("waxed_reflection");
    expect(Array.from(materialSelect.options).map(({ value, textContent }) => ({
      value,
      label: textContent,
    }))).toEqual([
      { value: "default", label: "原始地图材质（不替换）" },
      { value: "waxed_reflection", label: "打蜡反光倒影" },
      { value: "waxed_reflection_strong", label: "加强打蜡反光" },
    ]);
    expect(screen.getByRole("combobox", { name: "高级播放天气效果" }).options).toHaveLength(9);
    expect(screen.queryByText(/地表积雪/)).toBeNull();
    fireEvent.change(materialSelect, { target: { value: "default" } });
    expect(onRecordingMapMaterialChange).toHaveBeenCalledWith("default");
    expect(onRecordingWeatherEffectChange).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("combobox", { name: "高级播放天气效果" }), { target: { value: "rain" } });
    expect(onRecordingMapMaterialChange).toHaveBeenCalledWith("default");
    expect(onRecordingWeatherEffectChange).toHaveBeenCalledWith("rain");
    expect(onRecordingSkyboxChange).toHaveBeenCalledWith("default");

    const preview = screen.getByTestId("demo-play-preview");
    expect(screen.queryByTestId("demo-play-input-hud-option")).toBeNull();
    const materialOption = screen.getByTestId("demo-play-map-material-option");
    const skyboxOption = screen.getByTestId("demo-play-skybox-option");
    const warning = screen.getByTestId("demo-play-gameinfo-warning");
    expect(preview.compareDocumentPosition(materialOption) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(materialOption.compareDocumentPosition(skyboxOption) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByTestId("demo-play-weather-effect-option")).toBeNull();
    expect(skyboxOption.compareDocumentPosition(warning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("将临时修改 CS2 文件")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /普通播放/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /启动高级播放 Demo/ }));
    expect(onPlayAdvanced).toHaveBeenCalledTimes(1);
  });

  it("blocks playback while CS2 is running and allows a recheck", () => {
    const onRetry = vi.fn();
    render(
      <DemoPlayOptionsModal
        open
        demoLabel="match.dem"
        blockedReason="running"
        onRetry={onRetry}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText(/CS2\.exe 正在运行/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /启动高级播放 Demo/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /重新检测/ }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("keeps skybox selection available while rain defaults to Train overcast", () => {
    const onRecordingSkyboxChange = vi.fn();
    const onRecordingMapMaterialChange = vi.fn();
    const onRecordingWeatherEffectChange = vi.fn();
    render(
      <DemoPlayOptionsModal
        open
        demoLabel="dust2.dem"
        recordingSkybox="cartoon3"
        recordingMapMaterial="default"
        recordingWeatherEffect="rain"
        onRecordingSkyboxChange={onRecordingSkyboxChange}
        onRecordingMapMaterialChange={onRecordingMapMaterialChange}
        onRecordingWeatherEffectChange={onRecordingWeatherEffectChange}
        onClose={() => {}}
      />,
    );

    const skyboxSelect = screen.getByRole("combobox", { name: "高级播放天空盒" });
    expect(skyboxSelect.value).toBe("cartoon3");
    expect(skyboxSelect.disabled).toBe(false);
    expect(screen.getAllByText(/默认使用 Train 阴天天空/).length).toBeGreaterThan(0);

    const materialSelect = screen.getByRole("combobox", { name: "高级播放地图材质" });
    expect(materialSelect.value).toBe("default");
    expect(screen.getByRole("combobox", { name: "高级播放天气效果" }).value).toBe("rain");
    expect(materialSelect.disabled).toBe(false);
    expect(screen.getByRole("combobox", { name: "高级播放天气效果" }).options).toHaveLength(9);
    expect(onRecordingSkyboxChange).not.toHaveBeenCalled();
    expect(onRecordingWeatherEffectChange).not.toHaveBeenCalled();
    expect(onRecordingMapMaterialChange).not.toHaveBeenCalled();
  });

  it("shows the shared map-resource preparation state while launching", () => {
    render(
      <DemoPlayOptionsModal
        open
        demoLabel="match.dem"
        launchingMode="advanced"
        onClose={() => {}}
      />,
    );

    expect(screen.getByRole("status").textContent).toContain(
      "正在准备所需的地图资源，稍后将自动进入CS2。",
    );
    expect(screen.getByRole("dialog").firstElementChild.className).toContain("max-w-lg");
    expect(screen.getByTestId("demo-play-preparing").className).toContain("min-h-28");
    expect(screen.queryByTestId("demo-play-preview")).toBeNull();
    expect(screen.queryByRole("button", { name: /启动高级播放 Demo/ })).toBeNull();
  });
});
