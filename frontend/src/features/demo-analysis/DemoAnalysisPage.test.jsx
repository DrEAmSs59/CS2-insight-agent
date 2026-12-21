import { useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { AppShellProvider } from "../../context/AppShellContext";
import DemoAnalysisPage from "./DemoAnalysisPage";
import API from "../../api/api";
import { useLocaleStore } from "../../i18n/localeStore.js";
import { useReplayStore } from "./replay/replayStore";

const cosmeticsModuleGate = vi.hoisted(() => ({ ready: Promise.resolve() }));

vi.mock("./cosmetics/CosmeticsView", async (importOriginal) => {
  await cosmeticsModuleGate.ready;
  return importOriginal();
});

vi.mock("../../api/api", () => ({
  getDemoRadarMapUrl: vi.fn((mapName, layer = "") => `http://127.0.0.1:19871/api/demo/radar-map/${mapName}${layer ? `?layer=${layer}` : ""}`),
  getDemoUtilityMaskUrl: vi.fn((mapName, layer = "") => `http://127.0.0.1:19871/api/demo/utility-mask/${mapName}${layer ? `?layer=${layer}` : ""}`),
  default: {
    patch: vi.fn(),
    get: vi.fn().mockResolvedValue({ data: { avatars: {} } }),
    post: vi.fn().mockResolvedValue({
      data: {
        fps: 32,
        map_transform: { pos_x: 0, pos_y: 1024, scale: 1 },
        frames: [
          { tick: 200, time_sec: 0, players: [{ name: "ZywOo", team: "CT", x: 500, y: 500, yaw: 90, health: 100, armor: 100, has_helmet: true, money: 2450, equipment_value: 4700, inventory: ["AK-47", "Smoke Grenade", "Flashbang", "Flashbang", "C4 Explosive"], weapon: "ak47", is_alive: true, has_defuser: true, has_c4: true }] },
          { tick: 600, time_sec: 6.25, players: [{ name: "ZywOo", team: "CT", x: 502, y: 502, yaw: 80, health: 100, weapon: "ak47", is_alive: true, has_defuser: true }] },
          { tick: 700, time_sec: 7.8, players: [{ name: "ZywOo", team: "CT", x: 504, y: 504, yaw: 70, health: 100, weapon: "ak47", is_alive: true, has_defuser: true }] },
          { tick: 800, time_sec: 9.4, players: [{ name: "ZywOo", team: "CT", x: 506, y: 506, yaw: 60, health: 100, weapon: "ak47", is_alive: true, has_defuser: true }] },
          { tick: 860, time_sec: 10.3, players: [{ name: "ZywOo", team: "CT", x: 507, y: 507, yaw: 55, health: 100, weapon: "ak47", is_alive: true, has_defuser: true }] },
          { tick: 900, time_sec: 10.9, players: [{ name: "ZywOo", team: "CT", x: 508, y: 508, yaw: 50, health: 100, weapon: "ak47", is_alive: true, has_defuser: true }] },
          { tick: 1000, time_sec: 12.5, players: [{ name: "ZywOo", team: "CT", x: 512, y: 512, yaw: 45, health: 0, weapon: "16777215", is_alive: false, has_defuser: false }], shots: [{ tick: 1000, actor: "ZywOo", weapon: "ak47", x: 512, y: 512, yaw: 45, pitch: 0 }] },
        ],
      },
    }),
  },
}));

function buildShell(overrides = {}) {
  const players = [
    { name: "ZywOo", team: 2, team_name: "Vitality", kills: 23, deaths: 12, assists: 2, kd: 1.917, steam_id64: "1" },
    { name: "flameZ", team: 2, team_name: "Vitality", kills: 16, deaths: 16, assists: 4, kd: 1, steam_id64: "2" },
    { name: "b1t", team: 3, team_name: "NAVI", kills: 18, deaths: 16, assists: 3, kd: 1.125, steam_id64: "3" },
    { name: "iM", team: 3, team_name: "NAVI", kills: 14, deaths: 18, assists: 5, kd: 0.778, steam_id64: "4" },
  ];
  const stats = players.map((player, index) => ({
    ...player,
    team_key: index < 2 ? "a" : "b",
    kd: player.kills / player.deaths,
    adr: 96 - index * 8,
    kast: 82 - index * 5,
    hs_percent: 58 - index * 3,
    first_kills: 5 - index,
    first_deaths: index,
    trade_kills: 4 - Math.min(index, 3),
    trade_deaths: index,
    trade_kill_rate: 40,
    kpr: player.kills / 2,
    dpr: player.deaths / 2,
    survival_rate: 50,
    two_kill_rounds: 2,
    three_kill_rounds: 1,
    four_kill_rounds: 0,
    five_kill_rounds: 0,
    awp_kills: index === 0 ? 3 : 0,
    clutch_attempts: index === 0 ? 3 : 1,
    clutch_wins: index === 0 ? 2 : 0,
    utility_damage: 90 - index * 10,
    utility_damage_per_round: 8,
    average_equipment_value: 4300,
    rating: 1.2 - index * 0.1,
  }));
  const analysisWorkspace = {
    version: 1,
    map_name: "de_mirage",
    tick_rate: 64,
    map_transform: { pos_x: 0, pos_y: 1024, scale: 1 },
    team_a_name: "Vitality",
    team_b_name: "NAVI",
    team_a_score: 13,
    team_b_score: 9,
    duration_mins: 35,
    players: stats,
    rounds: [
      {
        round_number: 1,
        start_tick: 100,
        freeze_end_tick: 200,
        end_tick: 4200,
        duration_seconds: 62,
        winner_team_key: "a",
        team_a_score_after: 1,
        team_b_score_after: 0,
        team_a_side: "CT",
        team_b_side: "T",
        team_a_economy: "pistol",
        team_b_economy: "pistol",
        team_a_equipment_value: 4000,
        team_b_equipment_value: 4000,
        headline: "ZywOo 双杀守住 B 区",
        site: "B",
        tags: ["首杀", "2K"],
        bomb_initial_carrier: "ZywOo",
        shots: [{ tick: 1000, actor: "ZywOo", weapon: "ak47", x: 512, y: 512, yaw: 45, pitch: 0 }],
        events: [
          { type: "bomb_pickup", tick: 150, time_text: "00:00", actor: "ZywOo", x: 500, y: 500 },
          { type: "grenade", tick: 600, throw_tick: 520, time_text: "00:06", actor: "ZywOo", kind: "HE 手雷", x: 500, y: 500, trajectory: [{ tick: 520, x: 480, y: 480 }, { tick: 560, x: 490, y: 490 }, { tick: 600, x: 500, y: 500 }] },
          { type: "grenade", tick: 700, time_text: "00:07", actor: "ZywOo", kind: "燃烧弹", x: 504, y: 504 },
          { type: "grenade", tick: 800, time_text: "00:08", actor: "ZywOo", kind: "闪光弹", x: 508, y: 508 },
          { type: "grenade", tick: 900, throw_tick: 820, time_text: "00:10", actor: "ZywOo", kind: "烟雾弹", x: 512, y: 512, trajectory: [{ tick: 820, x: 490, y: 490 }, { tick: 860, x: 500, y: 500 }, { tick: 900, x: 512, y: 512 }] },
          { type: "plant", tick: 950, time_text: "00:11", actor: "ZywOo", site: "B", x: 516, y: 516 },
          { type: "kill", tick: 1000, time_text: "00:12", actor: "ZywOo", target: "b1t", weapon: "ak47", headshot: true, actor_x: 512, actor_y: 512, target_x: 520, target_y: 520 },
          { type: "explode", tick: 1100, time_text: "00:14", actor: "ZywOo" },
          { type: "explode", tick: 1200, time_text: "00:16", actor: "ZywOo" },
          { type: "kill", tick: 4300, time_text: "01:04", actor: "b1t", target: "ZywOo", weapon: "glock" },
        ],
      },
      {
        round_number: 2,
        start_tick: 4300,
        freeze_end_tick: 4500,
        end_tick: 8000,
        duration_seconds: 55,
        winner_team_key: "b",
        team_a_score_after: 1,
        team_b_score_after: 1,
        team_a_side: "CT",
        team_b_side: "T",
        team_a_economy: "full",
        team_b_economy: "force",
        team_a_equipment_value: 21500,
        team_b_equipment_value: 14200,
        headline: "NAVI 强起翻盘",
        tags: ["翻盘"],
        events: [],
      },
    ],
    summary: { mvp_player: "ZywOo", total_rounds: 2 },
  };
  return {
    aiMode: false,
    hasDemos: true,
    uploadedDemos: [
      { id: 7, filename: "1. ZywOo 23/12/2", path: "C:/demos/one.dem", players, match_meta: { map_name: "de_mirage", team_a_score: 13, team_b_score: 9, total_rounds: 22 } },
      { id: 12, filename: "6. 9208350252586674188_0.dem", path: "C:/demos/two.dem", players, match_meta: { map_name: "de_nuke", team_a_score: 11, team_b_score: 13, total_rounds: 24 } },
    ],
    matchTabsData: [
      { filename: "1. ZywOo 23/12/2", demo_filename: "one.dem", match_meta: { map_name: "de_mirage" }, parsed: true },
      { filename: "6. 9208350252586674188_0.dem", demo_filename: "two.dem", match_meta: { map_name: "de_nuke" }, parsed: true },
    ],
    currentMatchIndex: 0,
    setCurrentMatchIndex: vi.fn(),
    currentFilename: "1. ZywOo 23/12/2",
    players,
    matchMeta: { map_name: "de_mirage", team_a_name: "Vitality", team_b_name: "NAVI", team_a_score: 13, team_b_score: 9, total_rounds: 22 },
    currentParsed: null,
    analysisWorkspace,
    selectedPlayersList: players.map((player) => player.name),
    setSelectedPlayers: vi.fn(),
    handleParse: vi.fn().mockResolvedValue(undefined),
    parsing: false,
    parsingByIndex: {},
    anyDemoParsing: false,
    progressText: "",
    batchRecording: false,
    analysisInlineProgress: null,
    parsedPlayerNames: [],
    clips: [],
    roundTimeline: [],
    selectedClientClipUids: new Set(),
    queuedClientClipUidsForCurrentDemo: new Set(),
    currentActivePlayer: "",
    setActivePlayerTabs: vi.fn(),
    ensurePlayerAiReview: vi.fn().mockResolvedValue(true),
    aiReviewingPlayers: {},
    roundMontageMaxRounds: 24,
    freezeToDeathDraft: { picked: [] },
    setFreezeToDeathDraft: vi.fn(),
    handleToggleClip: vi.fn(),
    handleDequeueClip: vi.fn(),
    handleAddTimelineEventToQueue: vi.fn(),
    handleAddTimelineRoundToQueue: vi.fn(),
    handleAddTimelineEventsBatchToQueue: vi.fn(),
    handleRemoveTimelineEventFromQueue: vi.fn(),
    handleRemoveTimelineRoundFromQueue: vi.fn(),
    handleAddWeaponKillsToQueue: vi.fn(),
    selectedRegularCount: 0,
    regularSelectableTotal: 0,
    handleSelectAll: vi.fn(),
    handleDeselectAll: vi.fn(),
    handleAddSelectedToQueue: vi.fn(),
    handleAddCurrentPlayerHighlights: vi.fn(),
    handleAddCurrentPlayerFails: vi.fn(),
    canAddCurrentPlayerHighlights: false,
    canAddCurrentPlayerFails: false,
    queue: [],
    handleUpload: vi.fn(),
    handleResetDemo: vi.fn(),
    ...overrides,
  };
}

function renderPage(shell) {
  return render(
    <MemoryRouter>
      <AppShellProvider value={shell}><DemoAnalysisPage /></AppShellProvider>
    </MemoryRouter>,
  );
}

describe("DemoAnalysisPage Insight Agent flow", () => {
  beforeEach(() => {
    useLocaleStore.setState({ locale: "zh", effectiveLocale: "zh", hydrated: true, persistenceError: null });
    useReplayStore.setState({ entries: {}, activeKey: null });
    sessionStorage.clear();
    localStorage.clear();
    vi.clearAllMocks();
  });

  test("reads, edits and clears the selected demo's library note from the detail page", async () => {
    const notes = { "/demos/7/remark": "旧备注", "/demos/12/remark": "另一场" };
    const refreshDemoLibrary = vi.fn();
    const shell = buildShell({ refreshDemoLibrary });
    const openEditor = () => fireEvent.click(screen.getByRole("button", { name: "备注" }));
    const input = () => screen.findByRole("textbox", { name: "备注" });
    const save = () => fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await API.get.withImplementation(async (url) => ({
      data: Object.hasOwn(notes, url) ? { remark: notes[url] } : { avatars: {} },
    }), async () => {
      const view = renderPage(shell);
      openEditor();
      const field = await input();
      expect(field.value).toBe("旧备注");
      fireEvent.change(field, { target: { value: "复盘第六回合" } });
      API.patch.mockRejectedValueOnce(new Error("write failed"));
      save();
      expect((await screen.findByRole("alert")).textContent).toBe("保存失败");
      expect(field.value).toBe("复盘第六回合");
      expect(refreshDemoLibrary).not.toHaveBeenCalled();
      API.patch.mockImplementation(async (url, { remark }) => { notes[url] = remark; });
      save();
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "备注" })).toBeNull());
      expect(refreshDemoLibrary).toHaveBeenCalledWith(undefined, { manageLoading: false });
      openEditor();
      expect((await input()).value).toBe("复盘第六回合");
      view.unmount();
      renderPage({ ...shell, currentMatchIndex: 1 });
      openEditor();
      const nextField = await input();
      expect(nextField.value).toBe("另一场");
      fireEvent.change(nextField, { target: { value: "" } });
      save();
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "备注" })).toBeNull());
      expect(notes).toEqual({ "/demos/7/remark": "复盘第六回合", "/demos/12/remark": "" });
      API.patch.mockReset();
    });
  });

  test("localizes the six analysis views and cached demo events in English", async () => {
    const shell = buildShell();
    shell.analysisWorkspace.demo_fingerprint = "analysis-english-locale-test";
    const { container } = renderPage(shell);
    const openView = (name) => fireEvent.click(screen.getByRole("button", { name, exact: true }));
    const expectEnglish = () => {
      const labels = Array.from(container.querySelectorAll("[title], [aria-label], [alt]"))
        .flatMap((node) => ["title", "aria-label", "alt"].map((attr) => node.getAttribute(attr)))
        .filter(Boolean);
      expect(container.textContent).not.toMatch(/\p{Script=Han}/u);
      expect(labels.join("\n")).not.toMatch(/\p{Script=Han}/u);
    };

    openView("概览");
    expect(screen.getByRole("heading", { name: "比赛主线" })).toBeTruthy();
    act(() => useLocaleStore.getState().hydrate("en"));
    expect(screen.getByRole("heading", { name: "Match Story" })).toBeTruthy();
    expectEnglish();

    openView("Rounds");
    expect(screen.getByRole("heading", { name: "Round List" })).toBeTruthy();
    expect(screen.getByText("ZywOo held Site B with 2 kills")).toBeTruthy();
    expect(screen.getByText("Threw HE Grenade")).toBeTruthy();
    expectEnglish();

    openView("Economy");
    expect(screen.getByRole("heading", { name: "Economy Trend" })).toBeTruthy();
    expect(screen.getAllByText("Force buy").length).toBeGreaterThan(0);
    expectEnglish();

    openView("Players");
    expect(screen.getByRole("heading", { name: "Detailed Stats" })).toBeTruthy();
    expectEnglish();

    openView("2D Replay");
    await waitFor(() => expect(screen.getByLabelText("ZywOo carrying a defuse kit")).toBeTruthy());
    expect(screen.getByRole("button", { name: "Jump to event: ZywOo threw HE Grenade" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Jump to event: ZywOo killed b1t with AK-47 (headshot)" }));
    expect(await screen.findByTitle("C4 planted at Site B")).toBeTruthy();
    expectEnglish();

    const position = screen.getByRole("slider", { name: "Replay timeline" }).value;
    const requestCount = API.post.mock.calls.length;
    act(() => useLocaleStore.getState().hydrate("zh"));
    expect(screen.getByRole("slider", { name: "回放时间轴" }).value).toBe(position);
    expect(API.post).toHaveBeenCalledTimes(requestCount);
    act(() => useLocaleStore.getState().hydrate("en"));

    openView("Heatmap");
    await waitFor(() => expect(container.querySelector('[data-heatmap-mode="movement"]')?.getAttribute("aria-label"))
      .toBe("Full-match movement heatmap"));
    expect(screen.getByRole("button", { name: "Fit" })).toBeTruthy();
    expectEnglish();
  });

  test("defaults highlights to the first roster player without firing an AI request", () => {
    const shell = buildShell({
      currentParsed: {
        players: {
          ZywOo: { clips: [], round_timeline: [] },
          flameZ: { clips: [], round_timeline: [] },
        },
      },
      parsedPlayerNames: ["ZywOo", "flameZ"],
      currentActivePlayer: "",
    });
    renderPage(shell);

    expect(screen.queryByText("先选择一名玩家")).toBeNull();
    expect(screen.getAllByText("ZywOo").length).toBeGreaterThan(0);
    expect(shell.ensurePlayerAiReview).not.toHaveBeenCalled();
  });

  test("uses a fixed scoreboard and main analysis layout without a right rail", () => {
    const view = renderPage(buildShell());

    const workspace = screen.getByTestId("analysis-fixed-workspace");
    expect(within(workspace).getByTestId("analysis-scoreboard-panel")).toBeTruthy();
    expect(within(workspace).getByTestId("analysis-main-panel")).toBeTruthy();
    expect(within(workspace).getByTestId("analysis-match-summary-card").className).toContain("analysis-rail-card");
    expect(within(workspace).getByTestId("analysis-player-team-blue").className).toContain("analysis-player-team-card");
    expect(within(workspace).getByTestId("analysis-player-team-amber").className).toContain("analysis-player-team-card");
    expect(within(workspace).getByTestId("analysis-player-team-blue").className).toContain("h-full");
    expect(within(workspace).getByTestId("analysis-player-team-amber").className).toContain("h-full");
    expect(within(workspace).getByTestId("analysis-player-team-list").className).toContain("grid-rows-2");
    expect(within(workspace).getByTestId("analysis-player-team-list").className).toContain("gap-3");
    expect(within(workspace).getByText("选择玩家").closest("header")?.className).not.toContain("border");
    expect(view.container.querySelector('[data-testid="dock-row-analysis-workspace"]')).toBeNull();
    expect(screen.getByTestId("scoreboard-adr-ZywOo").textContent).toBe("ADR96");
    expect(screen.queryByRole("button", { name: "编辑布局" })).toBeNull();
    expect(screen.queryByText("玩家与操作")).toBeNull();
  });

  test("the selector only contains demos uploaded or selected for this session", () => {
    const shell = buildShell();
    renderPage(shell);

    fireEvent.click(
      screen.getAllByRole("button", { name: "切换 Demo" })
        .find((button) => button.getAttribute("aria-haspopup") === "listbox"),
    );
    const listbox = screen.getByRole("listbox", { name: "本次载入的 Demo" });
    const options = within(listbox).getAllByRole("option");
    expect(options).toHaveLength(2);
    expect(within(listbox).getByText("one.dem")).toBeTruthy();
    expect(within(listbox).getByText("two.dem")).toBeTruthy();
    expect(screen.getByText("本次载入的 Demo · 2")).toBeTruthy();

    fireEvent.click(options[1]);
    expect(shell.setCurrentMatchIndex).toHaveBeenCalledWith(1);
  });

  test("loads optional Steam CDN avatars and keeps the Demo player color", async () => {
    const shell = buildShell();
    shell.players = shell.players.map((player, index) => (
      index === 0
        ? { ...player, steam_id64: "76561198000000001", player_color: "purple" }
        : player
    ));
    API.get.mockResolvedValueOnce({
      data: {
        enabled: true,
        avatars: {
          "76561198000000001": "https://avatars.cloudflare.steamstatic.com/abc_full.jpg",
        },
      },
    });

    const view = renderPage(shell);

    await waitFor(() => expect(API.get).toHaveBeenCalledWith("/steam/player-avatars", {
      params: { steam_ids: "76561198000000001" },
    }));
    const avatars = await screen.findAllByAltText("ZywOo Steam avatar");
    const avatar = avatars[0];
    const avatarFrame = avatar.parentElement;
    expect(avatar.getAttribute("src")).toContain("avatars.cloudflare.steamstatic.com");
    avatars.forEach((item) => {
      expect(item.parentElement?.getAttribute("data-player-color-source")).toBe("demo");
      expect(item.parentElement?.getAttribute("style")).toContain("--cs2-player-purple");
    });

    avatars.forEach((item) => fireEvent.error(item));
    expect(view.container.querySelector('img[alt="ZywOo Steam avatar"]')).toBeNull();
    expect(avatarFrame?.textContent).toContain("Z");
  });

  test("a failed match does not block completed results after batch parsing", () => {
    const shell = buildShell({
      parsingByIndex: {}, anyDemoParsing: false, parsing: false,
      analysisInlineProgress: { active: false, text: "1 failed" },
      matchTabsData: [
        { filename: "one.dem", parsed: true },
        { filename: "two.dem", parsed: false },
      ],
    });
    const view = renderPage(shell);
    expect(view.container.querySelector('[aria-busy="true"]')).toBeNull();
    expect(view.container.querySelector('[data-testid="demo-analysis-header-container"]')).toBeTruthy();
  });

  test("keeps batch parsing inside the upload box until every demo is ready", () => {
    const shell = buildShell({
      parsingByIndex: { 0: true },
      anyDemoParsing: true,
      analysisInlineProgress: { active: true, text: "正在自动解析每个 Demo 的全部玩家（1/2）…" },
      matchTabsData: [
        { filename: "one.dem", parsed: true },
        { filename: "two.dem", parsed: true },
      ],
    });
    renderPage(shell);

    expect(screen.getByRole("status").getAttribute("aria-busy")).toBe("true");
    expect(screen.getByText("正在自动解析每个 Demo 的全部玩家（1/2）…")).toBeTruthy();
    expect(screen.queryByText("PREVIEW")).toBeNull();
    expect(screen.queryByRole("button", { name: "2D 回放" })).toBeNull();
    expect(screen.queryByText("13")).toBeNull();
    expect(screen.queryByText(/DAK|analysis-kit|数据包/i)).toBeNull();
  });

  test("removes the preview label and resets the loaded demo set from the header", () => {
    const shell = buildShell();
    renderPage(shell);

    expect(screen.queryByText("PREVIEW")).toBeNull();
    fireEvent.click(
      screen.getAllByRole("button", { name: "切换 Demo" })
        .find((button) => !button.hasAttribute("aria-haspopup")),
    );
    expect(shell.handleResetDemo).toHaveBeenCalledTimes(1);
  });

  test("renders real roster and match summary from the original parser state", () => {
    renderPage(buildShell());
    fireEvent.click(screen.getByRole("button", { name: "概览" }));

    expect(screen.getByRole("heading", { name: "Vitality" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "NAVI" })).toBeTruthy();
    expect(screen.getByText("23", { selector: "td" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "比赛主线" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "本局洞察" })).toBeNull();
    expect(screen.getByRole("heading", { name: "关键回合" })).toBeTruthy();
    const overviewToneTags = document.querySelectorAll("[data-overview-tone-tag]");
    expect(overviewToneTags.length).toBeGreaterThan(0);
    overviewToneTags.forEach((tag) => expect(tag.className).not.toMatch(/bg-(amber|sky|violet)-500\/10/));
    document.querySelectorAll("[data-overview-neutral-tag]").forEach((tag) => {
      expect(tag.className).toContain("bg-cs2-bg-input");
      expect(tag.className).not.toContain("/40");
    });
    expect(screen.getByRole("heading", { name: "全场数据" })).toBeTruthy();
    expect(screen.getByTestId("overview-team-scoreboard-a").className).toContain("bg-cs2-bg-card");
    expect(screen.getByTestId("overview-team-scoreboard-b").className).toContain("bg-cs2-bg-card");
    expect(screen.getByTestId("overview-team-scoreboard-header-a").className).toContain("bg-cs2-cyan-surface");
    expect(screen.getByTestId("overview-team-scoreboard-header-a").className).toContain("text-cs2-cyan-on-surface");
    expect(screen.getByTestId("overview-team-scoreboard-header-b").className).toContain("bg-cs2-amber-surface");
    expect(screen.getByTestId("overview-team-scoreboard-header-b").className).toContain("text-cs2-amber-on-surface");
    expect(screen.getByTestId("overview-team-scoreboard-mark-a").className).toContain("bg-cs2-cyan-on-surface");
    expect(screen.getByTestId("overview-team-scoreboard-mark-b").className).toContain("bg-cs2-amber-on-surface");
    expect(screen.getByTestId("overview-team-scoreboard-header-a").className).not.toMatch(/\/\d+/);
    expect(screen.getByTestId("overview-team-scoreboard-header-b").className).not.toMatch(/\/\d+/);
    expect(screen.queryByRole("heading", { name: "全场计分板" })).toBeNull();
    expect(screen.queryByText("详细战报")).toBeNull();
    expect(screen.queryByText("最佳")).toBeNull();
    expect(screen.getByText(/35 分钟/)).toBeTruthy();
    expect(screen.queryByText(/、Rating /)).toBeNull();
    expect(screen.queryByText(/DAK|analysis-kit|数据包/i)).toBeNull();
  });

  test("keeps all eight analysis workspaces backed by parsed match data", async () => {
    const view = renderPage(buildShell());

    const analysisNavigation = screen.getByRole("navigation", { name: "Demo 分析视图" });
    expect(within(analysisNavigation).getAllByRole("button").map((button) => button.textContent)).toEqual([
      "高光与录制", "概览", "2D 回放", "热力图", "回合", "经济", "玩家", "饰品",
    ]);
    expect(analysisNavigation.closest('[data-testid="analysis-view-navigation-card"]')).toBeTruthy();
    expect(analysisNavigation.closest(".analysis-center-surface")).toBeNull();
    expect(screen.getByTestId("analysis-view-content-card").className).toContain("analysis-center-surface");
    expect(analysisNavigation.closest('[data-dock-panel="right-rail"]')).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    expect(screen.getByRole("slider", { name: "回放时间轴" })).toBeTruthy();
    expect(screen.getByAltText("de_mirage 雷达地图").getAttribute("src")).toBe("http://127.0.0.1:19871/api/demo/radar-map/de_mirage");
    await waitFor(() => expect(screen.getByText("64 Hz", { exact: false })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "前进 5 秒" }));
    expect(Number(screen.getByRole("slider", { name: "回放时间轴" }).value)).toBeCloseTo(0.8);
    fireEvent.click(screen.getByRole("button", { name: "后退 5 秒" }));
    expect(Number(screen.getByRole("slider", { name: "回放时间轴" }).value)).toBeCloseTo(0);
    expect(screen.getByLabelText("时间轴事件图例").textContent).toContain("击杀");
    expect(screen.getByLabelText("时间轴事件图例").textContent).toContain("道具");
    expect(screen.getByLabelText("时间轴事件图例").textContent).toContain("下包");
    expect(view.container.querySelector('[data-event-kind="kill"] > span')?.className).toContain("rounded-full");
    expect(view.container.querySelector('[data-event-kind="utility"] > span')?.className).toContain("rounded-full");
    expect(view.container.querySelector('[data-event-kind="plant"] > span')?.className).toContain("rounded-full");
    expect(view.container.querySelector('[data-event-kind="plant"] > span')?.className).toContain("bg-orange-600");
    expect(view.container.querySelectorAll('[data-testid="dock-row-analysis-replay-board"] .dock-panel__chrome-button')).toHaveLength(0);
    expect(API.post).toHaveBeenCalledWith(
      "/demo/replay/binary",
      expect.objectContaining({ start_tick: 200, end_tick: 4299, fps: 32 }),
      { responseType: "arraybuffer" },
    );
    expect(screen.queryByText(/^nan$/i)).toBeNull();
    expect(screen.queryByText("16777215")).toBeNull();
    expect(screen.getByText("1:55")).toBeTruthy();
    expect(screen.getByText("$2,450")).toBeTruthy();
    const weaponDisplay = screen.getByLabelText(/ZywOo 当前武器/);
    expect(weaponDisplay.textContent).toBe("");
    expect(weaponDisplay.querySelector('img[src$="/ak47.svg"]')?.className).toContain("h-[18px]");
    expect(screen.getByLabelText(/ZywOo 头盔和防弹衣/)).toBeTruthy();
    expect(screen.queryByText("100 头甲")).toBeNull();
    expect(view.container.querySelector('img[src$="/ak47.svg"]')).toBeTruthy();
    expect(view.container.querySelector('img[src$="/armor_helmet.svg"]')).toBeTruthy();
    expect(screen.getByLabelText("ZywOo 持有烟雾弹")).toBeTruthy();
    expect(screen.getByLabelText("ZywOo 持有烟雾弹").querySelector('img[src$="/smokegrenade.svg"]')).toBeTruthy();
    expect(screen.getByLabelText("ZywOo 持有闪光弹 2 枚")).toBeTruthy();
    expect(screen.getByLabelText("ZywOo 携带拆弹器")).toBeTruthy();
    expect(screen.getByLabelText("ZywOo 携带 C4")).toBeTruthy();
    expect(screen.getByLabelText("ZywOo 持有闪光弹 2 枚").querySelectorAll('img[src$="/flashbang.svg"]')).toHaveLength(2);
    const ctRosterSlot = view.container.querySelector('[data-replay-roster-slot="ZywOo"]');
    expect(ctRosterSlot?.getAttribute("data-side")).toBe("CT");
    expect(ctRosterSlot?.className).toContain("border-sky-300");
    expect(ctRosterSlot?.className).toContain("bg-[#07182a]");
    expect(ctRosterSlot?.querySelector("[data-health-fill]")?.className).toContain("replay-roster-health-fill--ct");
    expect(ctRosterSlot?.querySelector('[data-roster-region="identity"]')?.textContent).toContain("ZywOo");
    expect(ctRosterSlot?.querySelector('[data-roster-region="number"] span.rounded-full')?.textContent).toBe("0");
    expect(ctRosterSlot?.querySelector('[data-roster-region="number"] span.rounded-full')?.className).toContain("h-[18px]");
    expect(ctRosterSlot?.querySelector('[data-roster-region="economy"]')?.textContent).toContain("$2,450");
    expect(ctRosterSlot?.querySelector('[data-roster-region="kd"]')).toBeTruthy();
    expect(ctRosterSlot?.querySelector('[data-roster-region="weapon"] img[src$="/ak47.svg"]')).toBeTruthy();
    expect(ctRosterSlot?.querySelector('[data-roster-region="utility"] img[src$="/smokegrenade.svg"]')).toBeTruthy();
    expect(ctRosterSlot?.querySelector('[data-roster-region="objective"] img[src$="/defuser.svg"]')).toBeTruthy();
    expect(ctRosterSlot?.querySelector('[data-roster-region="utility"] img[src$="/defuser.svg"]')).toBeNull();
    expect(ctRosterSlot?.querySelector('[data-roster-region="objective"] img[src$="/c4.svg"]')).toBeTruthy();
    expect(ctRosterSlot?.querySelector('[data-roster-region="weapon"] img[src$="/c4.svg"]')).toBeNull();
    expect(ctRosterSlot?.querySelector('[data-roster-region="number"]')?.className).toContain("row-start-3");
    expect(ctRosterSlot?.querySelector('[data-roster-region="objective"]')?.className).toContain("items-end");
    expect(ctRosterSlot?.querySelector('[data-roster-region="health"]')?.textContent).toContain("100HP");
    expect(ctRosterSlot?.querySelector('[data-roster-region="armor"] img[src$="/armor_helmet.svg"]')).toBeTruthy();
    expect(ctRosterSlot?.closest(".replay-roster-surface")).toBeTruthy();
    expect(ctRosterSlot?.closest(".replay-roster")?.className).toContain("h-fit");
    expect(view.container.querySelector(".replay-radar-surface")).toBeTruthy();
    expect(ctRosterSlot?.getAttribute("data-smoked")).toBe("false");
    expect(ctRosterSlot?.getAttribute("data-burning")).toBe("false");
    expect(ctRosterSlot?.getAttribute("data-blinded")).toBe("false");
    expect(ctRosterSlot?.querySelector('img[alt*="Steam"]')).toBeNull();
    expect(ctRosterSlot?.querySelector("span.rounded-full")?.textContent).toBe("0");
    const tRosterSlot = view.container.querySelector('[data-replay-roster-slot="b1t"]');
    expect(tRosterSlot?.getAttribute("data-side")).toBe("T");
    expect(tRosterSlot?.className).toContain("border-amber-200");
    expect(tRosterSlot?.className).toContain("bg-[#1b1707]");
    expect(tRosterSlot?.querySelector('[data-roster-region="objective"]')?.className).toContain("items-start");
    expect(tRosterSlot?.querySelector("[data-health-fill]")?.className).toContain("replay-roster-health-fill--t");
    expect(tRosterSlot?.className).toContain("replay-observer-slot");
    expect(screen.getByLabelText("ZywOo 携带 C4").querySelector('img[src$="/c4.svg"]')).toBeTruthy();
    expect(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 HE 手雷" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 HE 手雷" }));
    await waitFor(() => expect(screen.getByTitle("ZywOo HE 手雷")).toBeTruthy());
    expect(view.container.querySelector(".demo-explosion-effect")).toBeTruthy();
    fireEvent.change(screen.getByRole("slider", { name: "回放时间轴" }), { target: { value: "2" } });
    await waitFor(() => expect(view.container.querySelector(".demo-explosion-effect")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 燃烧弹" }));
    await waitFor(() => expect(screen.getByTitle(/ZywOo 燃烧弹 · 剩余/)).toBeTruthy());
    expect(view.container.querySelector(".demo-fire-effect")).toBeTruthy();
    expect(view.container.querySelector(".demo-fire-effect")?.parentElement?.className).toContain("h-[30px]");
    expect(view.container.querySelector(".demo-fire-effect")?.parentElement?.getAttribute("style")).not.toContain("border");
    expect(view.container.querySelector('.demo-fire-effect img[src$="/molotov.svg"]')).toBeTruthy();
    expect(view.container.querySelector(".demo-fire-effect")?.textContent).not.toContain("火");
    expect(view.container.querySelector(".demo-duration-ring")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 闪光弹" }));
    await waitFor(() => expect(screen.getByTitle("ZywOo 闪光弹")).toBeTruthy());
    expect(view.container.querySelector(".demo-flash-effect")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 烟雾弹" }));
    await waitFor(() => expect(screen.getByTitle(/ZywOo 烟雾弹 · 剩余/)).toBeTruthy());
    expect(screen.getByTitle(/ZywOo 烟雾弹 · 剩余/).className).toContain("h-[32px]");
    expect(screen.getByTitle(/ZywOo 烟雾弹 · 剩余/).getAttribute("style")).not.toContain("border");
    expect(view.container.querySelector('.demo-grenade-trajectory[data-side="CT"]')?.getAttribute("stroke")).toBe("#38bdf8");
    expect(view.container.querySelector('.demo-grenade-trajectory[data-side="CT"]')?.getAttribute("stroke-width")).toBe("2.25");
    expect(view.container.querySelector('.demo-grenade-trajectory[data-side="CT"]')?.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    expect(view.container.querySelector('.demo-grenade-trajectory[data-side="CT"]')?.getAttribute("stroke-dasharray")).toBeNull();
    fireEvent.change(screen.getByRole("slider", { name: "回放时间轴" }), { target: { value: "4" } });
    await waitFor(() => expect(view.container.querySelector('.demo-grenade-trajectory[data-side="CT"]')).toBeTruthy());
    expect(view.container.querySelector(".demo-grenade-projectile")?.parentElement?.className).toContain("transition-[left,top]");
    expect(view.container.querySelector(".demo-grenade-projectile")?.parentElement?.getAttribute("data-side")).toBe("CT");
    expect(view.container.querySelector(".demo-grenade-projectile")?.getAttribute("style")).toContain("background-color: rgb(56, 189, 248)");
    expect(view.container.querySelector("style")?.textContent).not.toContain("demo-projectile-pulse");
    const killMarker = screen.getByRole("button", { name: "定位事件：ZywOo 使用 ak47 击杀 b1t（爆头）" });
    fireEvent.click(killMarker);
    await waitFor(() => expect(screen.getByRole("slider", { name: "回放时间轴" })).toHaveProperty("value", "6"));
    expect(screen.getByTitle(/ZywOo 烟雾弹 · 剩余/)).toBeTruthy();
    expect(screen.getByTitle(/ZywOo 燃烧弹 · 剩余/)).toBeTruthy();
    expect(screen.getByTitle("C4 已放置 · B 区")).toBeTruthy();
    expect(screen.getByTitle("C4 已放置 · B 区").querySelector('img[src$="/c4.svg"]')).toBeTruthy();
    expect(screen.getByTitle("C4 已放置 · B 区").className).toContain("z-[4]");
    expect(screen.getByTitle("C4 已放置 · B 区").querySelectorAll(".planted-c4-ring")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "定位事件：ZywOo 在 B 区下包" })).toBeTruthy();
    const killFeed = view.container.querySelector('[aria-live="polite"]');
    expect(within(killFeed).getByText("ZywOo").getAttribute("data-side")).toBe("CT");
    expect(within(killFeed).getByText("ZywOo").className).toContain("text-sky-300");
    expect(within(killFeed).getByText("b1t").getAttribute("data-side")).toBe("T");
    expect(within(killFeed).getByText("b1t").className).toContain("text-amber-300");
    expect(view.container.querySelector(".demo-player-direction-arrow")).toBeTruthy();
    expect(view.container.querySelector(".demo-player-marker")?.className).toContain("rounded-full");
    expect(view.container.querySelector('.demo-player-marker[data-player-number="0"]')?.textContent).toBe("0");
    fireEvent.click(screen.getByRole("button", { name: "ID" }));
    expect(view.container.querySelector('.demo-player-marker[data-player-number="0"]')?.getAttribute("data-player-label-mode")).toBe("id");
    expect(view.container.querySelector('.demo-player-marker[data-player-number="0"]')?.textContent).toBe("Z");
    expect(view.container.querySelector(".demo-player-id-label")?.textContent).toBe("ZywOo");
    expect(view.container.querySelector(".demo-player-marker-anchor")?.className).toContain("-translate-y-1/2");
    expect(view.container.querySelector(".demo-player-id-label")?.className).toContain("absolute");
    expect(view.container.querySelector(".demo-player-id-label")?.className).toContain("top-full");
    fireEvent.click(screen.getByRole("button", { name: "序号" }));
    expect(view.container.querySelector('.demo-player-marker[data-player-number="0"]')?.textContent).toBe("0");
    expect(view.container.querySelector(".demo-player-id-label")).toBeNull();
    expect(view.container.querySelector(".replay-trajectory-layer")?.className.baseVal).toContain("z-[10]");
    expect(view.container.querySelector(".demo-player-trace")?.getAttribute("stroke-width")).toBe("1.8");
    expect(view.container.querySelector(".demo-player-trace")?.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    expect(view.container.querySelector(".demo-shot-tracer")?.getAttribute("stroke-width")).toBe("1.8");
    expect(view.container.querySelector(".demo-shot-tracer")?.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    expect(view.container.querySelector(".demo-shot-tracer")?.getAttribute("opacity")).toBe("1");
    await waitFor(() => expect(view.container.querySelector(".demo-death-line")).toBeTruthy());
    expect(view.container.querySelector(".demo-death-line")?.getAttribute("stroke-width")).toBe("1.6");
    expect(view.container.querySelector(".demo-death-circle")?.getAttribute("stroke-width")).toBe("1.3");
    expect(view.container.querySelector(".demo-death-x")?.getAttribute("stroke-width")).toBe("1.2");
    expect(screen.getByRole("slider", { name: "回放时间轴" }).getAttribute("step")).toBe("0.01");
    expect(view.container.querySelector("style")?.textContent).toContain(".demo-shot-tracer { filter:none; }");
    expect(screen.getAllByText("b1t", { selector: "span" }).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "回合" }));
    expect(screen.getByRole("heading", { name: "回合列表" })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "胜方" }).closest('[data-testid="analysis-main-panel"]')).toBeTruthy();
    expect(screen.getByText("ZywOo 双杀守住 B 区")).toBeTruthy();
    expect(screen.getByText("全枪全弹")).toBeTruthy();
    expect(screen.getAllByText("CT 胜").length).toBeGreaterThan(0);
    expect(screen.queryByText("2K")).toBeNull();
    expect(screen.queryByText(/生效/)).toBeNull();
    expect(screen.getAllByText("C4 爆炸")).toHaveLength(1);
    const roundPanel = screen.getByRole("heading", { name: /第 1 回合/ }).closest("section");
    expect(roundPanel?.querySelector('img[src$="/ak47.svg"]')).toBeTruthy();
    expect(roundPanel?.querySelector('img[src$="/headshot.svg"]')).toBeTruthy();
    const killRow = roundPanel?.querySelector('img[src$="/ak47.svg"]')?.closest(".whitespace-nowrap")?.parentElement?.parentElement;
    expect(killRow?.textContent).toContain("ZywOo");
    expect(killRow?.textContent).toContain("b1t");
    expect(within(roundPanel).queryByText(/使用 ak47/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "玩家" }));
    expect(screen.getByText("详细数据")).toBeTruthy();
    expect(screen.getAllByTestId("analysis-metric-card")).toHaveLength(4);
    screen.getAllByTestId("analysis-metric-card").forEach((card) => {
      expect(card.className).toContain("rounded-[10px]");
      expect(card.className).not.toContain("border-l-2");
    });
    screen.getAllByTestId("analysis-stat-track").forEach((track) => {
      expect(track.className).toContain("bg-cs2-border-subtle");
      expect(track.className).not.toContain("bg-cs2-bg-input");
    });
    expect(screen.queryByRole("button", { name: /生成 AI 点评/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "返回概览" }));
    expect(screen.getByRole("heading", { name: "比赛主线" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "经济" }));
    expect(screen.getByRole("heading", { name: "经济走势" })).toBeTruthy();
    expect(screen.getAllByText("R1").length).toBeGreaterThan(0);
    expect(screen.queryByText("平均装备差")).toBeNull();
    expect(screen.queryByText("双方最低装备总值")).toBeNull();
  });

  test("loads the whole-match heatmap as an independent analysis workspace", async () => {
    const view = renderPage(buildShell());

    fireEvent.click(screen.getByRole("button", { name: "热力图" }));

    expect(screen.getByRole("heading", { name: "整场热力图" })).toBeTruthy();
    expect(screen.queryByRole("slider", { name: "回放时间轴" })).toBeNull();
    expect(screen.getByRole("group", { name: "热力图类型" })).toBeTruthy();
    const sideSelector = screen.getByRole("group", { name: "热力图阵营" });
    expect(within(sideSelector).getByRole("button", { name: "全部" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("group", { name: "热力图玩家列表" })).toBeNull();
    expect(screen.getByTestId("heatmap-focused-player").textContent).toBe("ZywOo");
    const mapSurface = screen.getByTestId("heatmap-map-surface");
    expect(mapSurface.className).toContain("heatmap-map-surface");
    expect(mapSurface.className).toContain("aspect-[3/2]");
    expect(screen.getByTestId("heatmap-map-plane").className).toContain("aspect-square");
    const zoomGroup = mapSurface.querySelector('[role="group"]');
    const zoomButtons = within(zoomGroup).getAllByRole("button");
    fireEvent.click(zoomButtons[1]);
    expect(screen.getByTestId("heatmap-map-surface").getAttribute("data-zoom")).toBe("1.20");
    fireEvent.click(zoomButtons[2]);
    expect(screen.getByTestId("heatmap-map-surface").getAttribute("data-zoom")).toBe("1.00");
    fireEvent.click(zoomButtons[0]);
    expect(screen.getByTestId("heatmap-map-surface").getAttribute("data-zoom")).toBe("0.83");
    fireEvent.click(zoomButtons[2]);
    expect(screen.getByTestId("heatmap-map-surface").getAttribute("data-zoom")).toBe("1.00");
    const wheelEvent = new WheelEvent("wheel", {
      bubbles: true,
      cancelable: true,
      clientX: 120,
      clientY: 120,
      deltaY: -100,
    });
    fireEvent(screen.getByTestId("heatmap-map-surface"), wheelEvent);
    expect(wheelEvent.defaultPrevented).toBe(true);
    expect(screen.getByTestId("heatmap-map-surface").getAttribute("data-zoom")).toBe("1.20");
    fireEvent.click(zoomButtons[2]);
    const wheelOutEvent = new WheelEvent("wheel", {
      bubbles: true,
      cancelable: true,
      clientX: 120,
      clientY: 120,
      deltaY: 100,
    });
    fireEvent(screen.getByTestId("heatmap-map-surface"), wheelOutEvent);
    expect(wheelOutEvent.defaultPrevented).toBe(true);
    expect(mapSurface.getAttribute("data-zoom")).toBe("0.83");
    vi.spyOn(mapSurface, "getBoundingClientRect").mockReturnValue({
      width: 600,
      height: 600,
      top: 0,
      right: 600,
      bottom: 600,
      left: 0,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });
    const firePointer = (type, properties) => {
      const event = new Event(type, { bubbles: true, cancelable: true });
      Object.entries(properties).forEach(([key, value]) => {
        Object.defineProperty(event, key, { configurable: true, value });
      });
      fireEvent(mapSurface, event);
    };
    firePointer("pointerdown", { button: 0, pointerId: 7, clientX: 200, clientY: 200 });
    firePointer("pointermove", { pointerId: 7, clientX: 240, clientY: 225 });
    firePointer("pointerup", { pointerId: 7, clientX: 240, clientY: 225 });
    await waitFor(() => expect(mapSurface.getAttribute("data-offset-x")).toBe("40"));
    expect(mapSurface.getAttribute("data-offset-y")).toBe("25");
    expect(screen.getByRole("button", { name: "选择 ZywOo" }).getAttribute("data-active")).toBe("true");
    expect(screen.getByText("统计回合")).toBeTruthy();
    expect(screen.queryByText("轨迹采样点")).toBeNull();
    expect(screen.queryByText(/播放期间不会重复计算/)).toBeNull();
    await waitFor(() => expect(view.container.querySelector('[data-heatmap-mode="movement"]')).toBeTruthy());
    expect(screen.getByAltText("de_mirage 走位热力图")).toBeTruthy();

    fireEvent.click(within(sideSelector).getByRole("button", { name: "CT" }));
    expect(screen.getByAltText("de_mirage CT 走位热力图")).toBeTruthy();
    fireEvent.click(within(sideSelector).getByRole("button", { name: "T" }));
    expect(screen.getByAltText("de_mirage T 走位热力图")).toBeTruthy();
    fireEvent.click(within(sideSelector).getByRole("button", { name: "全部" }));
    expect(API.post).toHaveBeenCalledWith(
      "/demo/replay/binary",
      expect.objectContaining({ path: "C:/demos/one.dem", fps: 32 }),
      { responseType: "arraybuffer" },
    );

    fireEvent.click(screen.getByRole("button", { name: "交战热点" }));
    expect(view.container.querySelector('[data-heatmap-mode="combat"]')).toBeTruthy();
    expect(screen.getByAltText("de_mirage 交战热力图")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "击杀热点" }));
    expect(view.container.querySelector('[data-heatmap-mode="kills"]')).toBeTruthy();
    expect(screen.getByAltText("de_mirage 击杀热力图")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "死亡热点" }));
    expect(view.container.querySelector('[data-heatmap-mode="deaths"]')).toBeTruthy();
    expect(screen.getByAltText("de_mirage 死亡热力图")).toBeTruthy();

    view.unmount();
    renderPage(buildShell({ currentActivePlayer: "b1t" }));
    expect(screen.getByTestId("heatmap-focused-player").textContent).toBe("b1t");
    expect(screen.getByRole("button", { name: "选择 b1t" }).getAttribute("data-active")).toBe("true");
  });

  test("restores the analysis workspace, replay round and playhead within the session", async () => {
    const shell = buildShell();
    const firstView = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(screen.getByRole("slider", { name: "回放时间轴" })).toBeTruthy());
    fireEvent.change(screen.getByRole("combobox", { name: "选择回合" }), { target: { value: "2" } });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "选择回合" }).value).toBe("2"));
    await waitFor(() => expect(screen.getByRole("slider", { name: "回放时间轴" }).max).not.toBe("0"));
    fireEvent.click(screen.getByRole("button", { name: "前进 5 秒" }));
    const savedPosition = Number(screen.getByRole("slider", { name: "回放时间轴" }).value);
    expect(savedPosition).toBeGreaterThan(0);

    firstView.unmount();
    renderPage(shell);

    await waitFor(() => expect(screen.getByRole("slider", { name: "回放时间轴" })).toBeTruthy());
    expect(screen.getByRole("combobox", { name: "选择回合" }).value).toBe("2");
    await waitFor(() => expect(Number(screen.getByRole("slider", { name: "回放时间轴" }).value)).toBeCloseTo(savedPosition));
  });

  test("repairs a cached workspace missing radar coordinates from the replay response", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      map_name: "cache",
      map_transform: null,
    };
    const view = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));

    await waitFor(() => expect(API.post).toHaveBeenCalledWith(
      "/demo/replay/binary",
      expect.objectContaining({ map_name: "de_cache", fps: 32 }),
      { responseType: "arraybuffer" },
    ));
    await waitFor(() => expect(view.container.querySelector('.demo-player-marker[data-player-number="0"]')).toBeTruthy());
    expect(screen.getByAltText("de_cache 雷达地图")).toBeTruthy();
    expect(screen.queryByText("当前地图缺少坐标变换元数据")).toBeNull();
  });

  test("switches Nuke upper and lower radar floors via camera scene", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      map_name: "de_nuke",
      map_transform: { pos_x: 0, pos_y: 1024, scale: 1, lower_level_max_units: -495 },
      rounds: shell.analysisWorkspace.rounds.map((round, index) => index === 0 ? {
        ...round,
        shots: [{ tick: 300, actor: "ZywOo", weapon: "ak47", x: 510, y: 510, yaw: 90, pitch: 0 }],
        events: [{
          type: "grenade",
          tick: 300,
          throw_tick: 200,
          actor: "ZywOo",
          kind: "烟雾弹",
          x: 510,
          y: 510,
          trajectory: [{ tick: 200, x: 500, y: 500 }, { tick: 300, x: 510, y: 510 }],
        }],
      } : round),
    };
    API.post.mockResolvedValueOnce({
      data: {
        frames: [
          {
            tick: 200,
            time_sec: 0,
            players: [
              { name: "ZywOo", team: "CT", x: 500, y: 500, z: 0, yaw: 90, health: 100, weapon: "ak47", is_alive: true },
              { name: "b1t", team: "T", x: 520, y: 520, z: -600, yaw: 0, health: 100, weapon: "glock", is_alive: true },
            ],
          },
          {
            tick: 300,
            time_sec: 1.5,
            players: [
              { name: "ZywOo", team: "CT", x: 510, y: 510, z: 0, yaw: 90, health: 100, weapon: "ak47", is_alive: true },
              { name: "b1t", team: "T", x: 530, y: 530, z: -600, yaw: 0, health: 100, weapon: "glock", is_alive: true },
            ],
          },
        ],
      },
    });
    const view = renderPage(shell);
    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));

    await waitFor(() => expect(screen.getByAltText("de_nuke 上层 雷达地图")).toBeTruthy());
    expect(screen.getByRole("group", { name: "地图楼层" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "上层" }).getAttribute("aria-pressed")).toBe("true");
    const scene = view.container.querySelector('.replay-scene.demo-radar-plane[data-map="de_nuke"]');
    expect(scene).toBeTruthy();
    expect(scene.getAttribute("style")).toContain("scale(");
    expect(screen.getByRole("group", { name: "地图缩放" })).toBeTruthy();
    fireEvent.change(screen.getByRole("slider", { name: "回放时间轴" }), { target: { value: "1" } });
    expect(view.container.querySelector('[title^="ZywOo ·"]')).toBeTruthy();
    expect(view.container.querySelector('[title^="b1t ·"]')).toBeNull();
    expect(view.container.querySelector('[data-player-trace="ZywOo"]')).toBeTruthy();
    expect(view.container.querySelector('[data-player-trace="b1t"]')).toBeNull();
    expect(view.container.querySelector(".demo-shot-tracer")).toBeTruthy();
    expect(view.container.querySelector(".demo-grenade-trajectory")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "下层" }));
    expect(screen.getByAltText("de_nuke 下层 雷达地图").getAttribute("src")).toContain("layer=lower");
    expect(screen.getByRole("button", { name: "下层" }).getAttribute("aria-pressed")).toBe("true");
    expect(view.container.querySelector('[title^="ZywOo ·"]')).toBeNull();
    expect(view.container.querySelector('[title^="b1t ·"]')).toBeTruthy();
    expect(view.container.querySelector('[data-player-trace="ZywOo"]')).toBeNull();
    expect(view.container.querySelector('[data-player-trace="b1t"]')).toBeTruthy();
    expect(view.container.querySelector(".demo-shot-tracer")).toBeNull();
    expect(view.container.querySelector(".demo-grenade-trajectory")).toBeNull();
  });

  test("shows the first player immediately but waits for an explicit click before requesting an AI review", () => {
    const shell = buildShell({
      aiMode: true,
      currentParsed: { players: { ZywOo: { clips: [{ clip_id: "clip-1", category: "highlight" }], match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
    });
    renderPage(shell);

    expect(screen.queryByText("先选择一名玩家")).toBeNull();
    expect(screen.getAllByText("ZywOo").length).toBeGreaterThan(0);
    expect(screen.queryByText(/AI 锐评/)).toBeNull();
    expect(shell.ensurePlayerAiReview).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "选择 ZywOo" }));
    expect(shell.ensurePlayerAiReview).toHaveBeenCalledTimes(1);
    expect(shell.ensurePlayerAiReview).toHaveBeenCalledWith("ZywOo", 0);
  });

  test("uses replay-frame shots when an older cached workspace has no shots field", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      rounds: shell.analysisWorkspace.rounds.map((round, index) => (
        index === 0 ? { ...round, shots: [] } : round
      )),
    };
    const view = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(API.post).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 使用 ak47 击杀 b1t（爆头）" }));
    await waitFor(() => expect(view.container.querySelector(".demo-shot-tracer")).toBeTruthy());
  });

  test("draws an inferred smoke trail for older cached workspaces without trajectories", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      rounds: shell.analysisWorkspace.rounds.map((round, index) => index === 0 ? {
        ...round,
        events: round.events.map((event) => event.kind === "烟雾弹" ? { ...event, throw_tick: undefined, trajectory: [] } : event),
      } : round),
    };
    const view = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(API.post).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 烟雾弹" }));
    await waitFor(() => expect(view.container.querySelector('.demo-grenade-trajectory[data-inferred="true"]')).toBeTruthy());
  });

  test("merges duplicate smoke records into one rendered trajectory", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      rounds: shell.analysisWorkspace.rounds.map((round, index) => index === 0 ? {
        ...round,
        events: [
          ...round.events,
          {
            type: "grenade",
            tick: 905,
            throw_tick: 824,
            time_text: "00:10",
            actor: "ZywOo",
            kind: "烟雾弹",
            x: 513,
            y: 512,
            trajectory: [{ tick: 824, x: 491, y: 490 }, { tick: 864, x: 501, y: 500 }, { tick: 905, x: 513, y: 512 }],
          },
        ],
      } : round),
    };
    const view = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(API.post).toHaveBeenCalled());
    fireEvent.change(screen.getByRole("slider", { name: "回放时间轴" }), { target: { value: "4" } });
    await waitFor(() => expect(view.container.querySelectorAll(".demo-grenade-projectile")).toHaveLength(1));
    fireEvent.click(screen.getAllByRole("button", { name: /定位事件：ZywOo 投掷 烟雾弹/ })[0]);
    await waitFor(() => expect(view.container.querySelectorAll(".demo-grenade-trajectory")).toHaveLength(1));
    expect(screen.getAllByTitle(/ZywOo 烟雾弹 · 剩余/)).toHaveLength(1);
  });

  test("renders a real long-distance smoke from its release instead of 2.25 seconds before landing", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      rounds: shell.analysisWorkspace.rounds.map((round, index) => index === 0 ? {
        ...round,
        start_tick: 35_918,
        freeze_end_tick: 35_918,
        end_tick: 36_500,
        events: [{
          type: "grenade",
          tick: 36_442,
          throw_tick: 35_934,
          actor: "ZywOo",
          kind: "烟雾弹",
          x: 512,
          y: 512,
          trajectory: [
            { tick: 35_934, x: 490, y: 490 },
            { tick: 36_326, x: 500, y: 500 },
            { tick: 36_440, x: 512, y: 512 },
          ],
        }],
      } : round),
    };
    API.post.mockResolvedValueOnce({
      data: {
        frames: [
          { tick: 35_918, time_sec: 0, players: [{ name: "ZywOo", team: "CT", x: 490, y: 490, z: 0, is_alive: true }] },
          { tick: 35_950, time_sec: 0.5, players: [{ name: "ZywOo", team: "CT", x: 491, y: 491, z: 0, is_alive: true }] },
          { tick: 36_326, time_sec: 6.375, players: [{ name: "ZywOo", team: "CT", x: 500, y: 500, z: 0, is_alive: true }] },
          { tick: 36_442, time_sec: 8.188, players: [{ name: "ZywOo", team: "CT", x: 512, y: 512, z: 0, is_alive: true }] },
        ],
      },
    });
    const view = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(API.post).toHaveBeenCalled());
    fireEvent.change(screen.getByRole("slider", { name: "回放时间轴" }), { target: { value: "1" } });

    await waitFor(() => expect(view.container.querySelector(".demo-grenade-projectile")).toBeTruthy());
    expect(view.container.querySelector('.demo-grenade-trajectory[data-inferred="true"]')).toBeNull();
    expect(view.container.querySelector(".demo-grenade-trajectory")).toBeTruthy();
  });

  test("rejects stale smoke paths whose long stationary tail belongs to another landing", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      rounds: shell.analysisWorkspace.rounds.map((round, index) => index === 0 ? {
        ...round,
        events: round.events.map((event) => event.kind === "烟雾弹" ? {
          ...event,
          throw_tick: 100,
          trajectory: [
            { tick: 100, x: 100, y: 100 },
            { tick: 200, x: 200, y: 200 },
            { tick: 899, x: -900, y: -900 },
          ],
        } : event),
      } : round),
    };
    const view = renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(API.post).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "定位事件：ZywOo 投掷 烟雾弹" }));
    await waitFor(() => expect(view.container.querySelector('.demo-grenade-trajectory[data-inferred="true"]')).toBeTruthy());
    expect(view.container.querySelectorAll(".demo-grenade-trajectory")).toHaveLength(1);
  });

  test("reconstructs round scores for cached workspaces that stored every round as zero", async () => {
    const shell = buildShell();
    shell.analysisWorkspace = {
      ...shell.analysisWorkspace,
      rounds: shell.analysisWorkspace.rounds.map((round, index) => ({
        ...round,
        winner_team_key: null,
        winner_side: index === 0 ? 3 : 2,
        team_a_score_before: 0,
        team_b_score_before: 0,
        team_a_score_after: 0,
        team_b_score_after: 0,
      })),
    };
    renderPage(shell);

    fireEvent.click(screen.getByRole("button", { name: "2D 回放" }));
    await waitFor(() => expect(API.post).toHaveBeenCalled());
    const roundSelect = screen.getByRole("combobox");
    expect(within(roundSelect).getByRole("option", { name: "回合 R1 · 1 : 0" })).toBeTruthy();
    expect(within(roundSelect).getByRole("option", { name: "回合 R2 · 1 : 1" })).toBeTruthy();
  });

  test("shows the AI insight banner only inside the clip-card view", () => {
    const clips = [];
    renderPage(buildShell({
      aiMode: true,
      currentActivePlayer: "ZywOo",
      currentParsed: { players: { ZywOo: { clips, ai_reviewed: true, match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
      clips,
    }));

    expect(screen.getByText("已按设置中的 AI 洞察模式，为 ZywOo 生成锐评。")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^回合时间线/ }));
    expect(screen.queryByText("已按设置中的 AI 洞察模式，为 ZywOo 生成锐评。")).toBeNull();
  });

  test("uses large highlight choices and keeps extra tags collapsed by default", () => {
    useLocaleStore.getState().hydrate("en");
    const tags = ["双杀", "三杀", "四杀", "首杀", "爆头", "盲狙", "穿墙杀", "混烟", "1v1 斗牛", "ECO翻盘"];
    const clips = tags.map((tag, index) => ({
      client_clip_uid: `clip-${index}`,
      category: "highlight",
      round: index + 1,
      start_tick: 100,
      end_tick: 400,
      context_tags: [tag],
    }));
    renderPage(buildShell({
      currentActivePlayer: "ZywOo",
      currentParsed: { players: { ZywOo: { clips, match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
      clips,
    }));

    const modes = screen.getByTestId("analysis-highlight-modes");
    expect(within(modes).getAllByRole("button")).toHaveLength(3);
    expect(within(modes).getByRole("button", { name: /^Clips/ }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("analysis-queue-tip")).toBeTruthy();
    const tagToggle = screen.getByRole("button", { name: "Expand Tags" });
    expect(tagToggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByTestId("highlight-tag-options")).toBeNull();
    fireEvent.click(tagToggle);
    expect(within(screen.getByTestId("highlight-tag-options")).getAllByRole("button")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Collapse Tags" }).getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(within(modes).getByRole("button", { name: /^Round timeline/ }));
    expect(screen.queryByTestId("highlight-tag-options")).toBeNull();
  });

  test("lists full-match compilations as cards with explicit queue buttons", () => {
    const clips = [
      {
        client_clip_uid: "regular-highlight",
        category: "highlight",
        round: 1,
        start_tick: 100,
        end_tick: 400,
        context_tags: ["首杀"],
      },
      {
        client_clip_uid: "all-kills",
        category: "compilation",
        compilation_kind: "all_kills",
        start_tick: 100,
        end_tick: 900,
        source_ticks: [[100, 200], [500, 600]],
        context_tags: ["🎬 全部击杀", "🎯 ZywOo × 25"],
      },
      {
        client_clip_uid: "all-deaths",
        category: "compilation",
        compilation_kind: "all_deaths",
        start_tick: 200,
        end_tick: 1000,
        source_ticks: [[200, 300]],
        context_tags: ["💀 全部死亡"],
      },
      {
        client_clip_uid: "round-compilation",
        category: "compilation",
        compilation_kind: "freeze_to_death",
        start_tick: 100,
        end_tick: 1000,
        source_ticks: [[100, 300], [500, 800]],
        freeze_to_death_round_filter: [1, 2],
        context_tags: ["🎬 回合合集"],
      },
    ];
    const shell = buildShell({
      currentActivePlayer: "ZywOo",
      currentParsed: { players: { ZywOo: { clips, match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
      clips,
      freezeToDeathDraft: { picked: [] },
      queuedClientClipUidsForCurrentDemo: new Set(["all-deaths"]),
      handleAddClipToQueue: vi.fn(),
    });
    const view = renderPage(shell);

    const packs = screen.getByTestId("analysis-compilation-packs");
    const quickQueue = screen.getByRole("region", { name: "快速入队" });
    expect(quickQueue.compareDocumentPosition(packs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(packs).getByText("全部击杀")).toBeTruthy();
    expect(within(packs).getByText("ZywOo × 25")).toBeTruthy();
    fireEvent.click(within(packs).getAllByRole("button", { name: "加入队列" })[0]);
    expect(shell.handleAddClipToQueue).toHaveBeenCalledWith("all-kills");
    fireEvent.click(within(packs).getByRole("button", { name: /已加入，点击移出录制队列/ }));
    expect(shell.handleDequeueClip).toHaveBeenCalledWith("all-deaths");

    expect(view.container.querySelectorAll(".analysis-list-surface [data-category='compilation']")).toHaveLength(0);
    expect(view.container.querySelectorAll(".analysis-list-surface [data-category='highlight']")).toHaveLength(1);
    expect(within(screen.getByTestId("analysis-tag-filters")).queryByRole("button", { name: /全部击杀/ })).toBeNull();

    fireEvent.click(within(packs).getByRole("button", { name: /选择回合/ }));
    const picker = screen.getByTestId("analysis-round-picker");
    expect(within(picker).getByRole("button", { name: /加入队列（0 个回合）/ }).disabled).toBe(true);
    fireEvent.click(within(picker).getByTitle("第 1 回合"));
    expect(shell.setFreezeToDeathDraft).toHaveBeenCalledWith({ picked: [1] });
  });

  test("adds a single clip from its card and filters by a clicked tag", () => {
    const clips = [
      { client_clip_uid: "a", category: "highlight", round: 1, start_tick: 1, end_tick: 2, context_tags: ["首杀"] },
      { client_clip_uid: "b", category: "highlight", round: 2, start_tick: 1, end_tick: 2, context_tags: ["爆头"] },
    ];
    const shell = buildShell({
      currentActivePlayer: "ZywOo",
      currentParsed: { players: { ZywOo: { clips, match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
      clips,
      handleAddClipToQueue: vi.fn(),
    });
    const view = renderPage(shell);
    const list = view.container.querySelector(".analysis-list-surface");
    fireEvent.click(within(list).getAllByRole("button", { name: "加入队列" })[1]);
    expect(shell.handleAddClipToQueue).toHaveBeenCalledWith("b");

    fireEvent.click(within(list).getByRole("button", { name: "首杀" }));
    expect(view.container.querySelectorAll(".analysis-list-surface [data-category='highlight']")).toHaveLength(1);
    expect(screen.getByText("「首杀」1 个")).toBeTruthy();
  });

  test("keeps analysis content expanded without nested collapse controls", () => {
    useLocaleStore.getState().hydrate("en");
    renderPage(buildShell({
      currentActivePlayer: "ZywOo",
      currentParsed: { players: { ZywOo: { clips: [], match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
      roundTimeline: [{
        round_number: 1,
        score_text: "1 : 0",
        events: [],
        summary: { kills: 0, deaths: 0, assists: 0 },
      }],
    }));

    fireEvent.click(screen.getByRole("button", { name: /^Round timeline/ }));
    expect(screen.getByTestId("round-timeline-item")).toBeTruthy();
    expect(screen.queryByText("Click to expand")).toBeNull();
    expect(screen.queryByText("Collapse round")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    const overviewContent = screen.getByTestId("analysis-overview-content");
    expect(overviewContent.className).toContain("w-full");
    expect(overviewContent.className).not.toContain("max-w-");
    expect(overviewContent.className).not.toContain("mx-auto");
    expect(screen.getByTestId("overview-full-scoreboard").querySelector("header button")).toBeNull();
  });

  test("shows the upload entry when no demo set has been loaded", () => {
    renderPage(buildShell({ hasDemos: false, uploadedDemos: [], matchTabsData: [], players: [], selectedPlayersList: [] }));
    expect(screen.getByText("上传单个或多个 Demo，或从 Demo 库勾选本次要分析的文件。")).toBeTruthy();
    expect(screen.getByText("前往 Demo 库")).toBeTruthy();
  });

  test("keeps round detail aligned with the active filters", () => {
    renderPage(buildShell());

    fireEvent.click(screen.getByRole("button", { name: "回合" }));
    fireEvent.click(screen.getByRole("button", { name: /R2/ }));
    expect(screen.getByRole("heading", { name: /第 2 回合/ })).toBeTruthy();

    fireEvent.change(screen.getByRole("combobox", { name: "胜方" }), { target: { value: "a" } });

    expect(screen.getByRole("heading", { name: /第 1 回合/ })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /第 2 回合/ })).toBeNull();
  });

  test("keeps selection actions docked and moves bulk queue actions into quick queue", () => {
    const shell = buildShell({
      currentParsed: { players: { ZywOo: { clips: [], match_meta: {} } } },
      parsedPlayerNames: ["ZywOo"],
      clips: [{
        client_clip_uid: "clip-1",
        category: "highlight",
        round: 1,
        round_won: true,
        start_tick: 100,
        end_tick: 400,
        kill_count: 1,
        context_tags: [],
      }],
      regularSelectableTotal: 1,
      canAddCurrentPlayerHighlights: true,
      canAddCurrentPlayerFails: true,
    });
    const view = renderPage(shell);

    const dockedActionBar = screen.getByTestId("clip-selection-action-bar");
    expect(dockedActionBar.getAttribute("data-compact")).toBe("false");
    expect(dockedActionBar.className).not.toContain("sticky");
    expect(dockedActionBar.parentElement?.className).toContain("analysis-center-surface");
    const selectAll = screen.getByRole("button", { name: "全选" });
    const deselectAll = screen.getByRole("button", { name: "取消" });
    const addPlayerHighlights = screen.getByRole("button", { name: "ZywOo 的全部高光入队" });
    const addPlayerFails = screen.getByRole("button", { name: "ZywOo 的全部下饭入队" });
    expect(selectAll.closest('[data-testid="analysis-main-panel"]')).toBeTruthy();
    expect(deselectAll.closest('[data-testid="analysis-main-panel"]')).toBeTruthy();
    expect(screen.queryByTestId("analysis-right-panel")).toBeNull();
    expect(addPlayerHighlights.compareDocumentPosition(addPlayerFails) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const quickQueue = screen.getByRole("region", { name: "快速入队" });
    expect(within(quickQueue).getByText("全部高光")).toBeTruthy();
    expect(within(quickQueue).getByText("全部下饭")).toBeTruthy();
    expect(quickQueue.contains(addPlayerHighlights)).toBe(true);
    expect(quickQueue.contains(addPlayerFails)).toBe(true);
    expect(dockedActionBar.contains(addPlayerHighlights)).toBe(false);
    expect(dockedActionBar.contains(addPlayerFails)).toBe(false);
    fireEvent.click(addPlayerHighlights);
    fireEvent.click(addPlayerFails);
    expect(shell.handleAddCurrentPlayerHighlights).toHaveBeenCalledTimes(1);
    expect(shell.handleAddCurrentPlayerFails).toHaveBeenCalledTimes(1);
    view.rerender(<MemoryRouter><AppShellProvider value={{ ...shell, batchRecording: true }}><DemoAnalysisPage /></AppShellProvider></MemoryRouter>);
    expect(addPlayerHighlights.disabled).toBe(true);
    expect(addPlayerFails.disabled).toBe(true);
  });

  test("uses the roster nickname in quick queue for SteamID-backed player keys", async () => {
    const steamId = "76561198981861845";
    const playerKey = `steamid:${steamId}`;
    const clip = {
      client_clip_uid: "clip-steamid-player",
      category: "highlight",
      round: 1,
      start_tick: 100,
      end_tick: 400,
      context_tags: [],
    };
    renderPage(buildShell({
      players: [{ name: "Hhippo", steam_id64: steamId, team: 2, kills: 14, deaths: 10, assists: 3 }],
      currentActivePlayer: playerKey,
      currentParsed: {
        players: {
          [playerKey]: {
            clips: [clip],
            match_meta: { target_player: "Hhippo", target_steam_id: steamId },
          },
        },
      },
      parsedPlayerNames: [playerKey],
      clips: [clip],
      regularSelectableTotal: 1,
      canAddCurrentPlayerHighlights: true,
    }));

    await waitFor(() => expect(API.get).toHaveBeenCalledWith("/steam/player-avatars", {
      params: { steam_ids: steamId },
    }));
    const quickQueue = screen.getByRole("region", { name: "快速入队" });
    expect(quickQueue.textContent).toContain("Hhippo");
    expect(quickQueue.textContent).not.toContain("steamid:");
    expect(quickQueue.textContent).not.toContain(steamId);
  });

  test("keeps restored cosmetics loading local while navigation and player data change", async () => {
    let release;
    cosmeticsModuleGate.ready = new Promise((resolve) => { release = resolve; });
    sessionStorage.setItem("cs2-session-demo-analysis:C%3A%2Fdemos%2Fone.dem:tab", JSON.stringify("cosmetics"));
    const shell = buildShell();
    shell.players = shell.players.map((player, index) => ({ ...player, steam_id64: `7656119800000000${index + 1}` }));
    function InteractivePage({ value }) {
      const [activePlayers, setActivePlayers] = useState({});
      return <MemoryRouter initialEntries={["/analysis"]}><AppShellProvider value={{ ...value, currentActivePlayer: activePlayers[value.currentMatchIndex] || "", setActivePlayerTabs: setActivePlayers }}><DemoAnalysisPage /></AppShellProvider></MemoryRouter>;
    }
    const view = render(<InteractivePage value={shell} />);
    const contentCard = screen.getByTestId("analysis-view-content-card");
    try {
      expect(contentCard.contains(screen.getByLabelText("正在加载页面"))).toBe(true);
      expect(screen.getByRole("button", { name: "饰品" }).getAttribute("aria-current")).toBe("page");

      fireEvent.click(screen.getByRole("button", { name: "选择 flameZ" }));
      fireEvent.click(screen.getByRole("button", { name: "概览" }));
      expect(screen.getByLabelText("选择 flameZ").getAttribute("data-active")).toBe("true");
      expect(screen.queryByLabelText("正在加载页面")).toBeNull();
      const latestShell = { ...shell, analysisWorkspace: { ...shell.analysisWorkspace, players: shell.players, cosmetics: { players: {
        [shell.players[1].steam_id64]: [{ catalog_id: 2002, def_index: 9, paint_index: 180, type: "weapon", name_zh: "AWP | 更新后的皮肤", name_en: "AWP | Updated finish", observed_teams: ["ct", "t"], catalog_exact: true, ownership_evidence: "demo_skin_table" }],
      } } } };
      view.rerender(<InteractivePage value={latestShell} />);
    } finally {
      await act(async () => {
        release();
        await vi.dynamicImportSettled();
      });
    }

    expect(screen.getByRole("button", { name: "概览" }).getAttribute("aria-current")).toBe("page");
    expect(screen.queryByTestId("cosmetics-view")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "饰品" }));
    expect(within(await screen.findByTestId("cosmetics-view", {}, { timeout: 15000 })).getByRole("heading", { name: "flameZ" })).toBeTruthy();
    expect(screen.getAllByText("更新后的皮肤").length).toBeGreaterThan(0);
    expect(screen.getByTestId("analysis-view-content-card")).toBe(contentCard);
    expect(API.get).toHaveBeenCalledWith("/demos/7/cosmetics/custom-plan", { params: { steamid: shell.players[1].steam_id64 } });
  });

  test("restores cosmetics with the first roster player and unmounts customization on tab changes", async () => {
    sessionStorage.setItem("cs2-session-demo-analysis:C%3A%2Fdemos%2Fone.dem:tab", JSON.stringify("cosmetics"));
    const shell = buildShell();
    shell.players = shell.players.map((player, index) => ({ ...player, steam_id64: `7656119800000000${index + 1}` }));
    renderPage(shell);
    expect(within(await screen.findByTestId("cosmetics-view", {}, { timeout: 15000 })).getByRole("heading", { name: "ZywOo" })).toBeTruthy();
    fireEvent.click(screen.getByTestId("cosmetics-customize"));
    expect(screen.queryByTestId("cosmetics-customize")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "概览" }));
    fireEvent.click(screen.getByRole("button", { name: "饰品" }));
    expect(await screen.findByTestId("cosmetics-customize")).toBeTruthy();
  });

  test("renders the analysis entry and navigation in English", () => {
    useLocaleStore.getState().hydrate("en");
    renderPage(buildShell());

    expect(screen.getByRole("heading", { name: "Demo Analysis" })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: "Demo analysis views" })).toBeTruthy();
    expect(screen.queryByText("Demo analysis views")).toBeNull();
    expect(screen.getByRole("button", { name: "2D Replay" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Switch demo" })).toBeTruthy();
    expect(document.documentElement.lang).toBe("en");
  });
});
