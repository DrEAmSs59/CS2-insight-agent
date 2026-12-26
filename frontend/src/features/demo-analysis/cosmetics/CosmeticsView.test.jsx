import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import CosmeticsView from "./CosmeticsView";
import { loadoutCandidates } from "./PlayerLoadoutEditor.jsx";
import { loadCustomSkinPlan, saveCustomSkinPlan } from "./saveCustomSkinPlan.js";

const desktopBridgeMock = vi.hoisted(() => ({
  openExternal: vi.fn(async () => {}),
  writeClipboardText: vi.fn(async () => {}),
}));

const launchCs2InspectOnHostMock = vi.hoisted(() => vi.fn(async () => ({ ok: true })));

vi.mock("../../../desktop/desktopBridge.js", () => ({
  desktopBridge: desktopBridgeMock,
}));

vi.mock("../../../api/cs2InspectApi.js", () => ({
  launchCs2InspectOnHost: launchCs2InspectOnHostMock,
}));

vi.mock("./saveCustomSkinPlan.js", () => ({
  saveCustomSkinPlan: vi.fn(async () => ({ ok: true })),
  loadCustomSkinPlan: vi.fn(async () => ({ ok: true, plan: null })),
}));

const STEAM_ID = "76561198000000001";

function cosmetic(overrides = {}) {
  return {
    catalog_id: 1001,
    def_index: 508,
    paint_index: 415,
    paint_seed: 80,
    paint_wear: 0.016897,
    item_id: 53009600926,
    type: "melee",
    name_en: "M9 Bayonet | Doppler",
    name_zh: "M9 刺刀 | 多普勒",
    rarity: "#eb4b4b",
    teams: 2,
    observed_teams: ["t", "ct"],
    catalog_exact: true,
    ownership_evidence: "demo_skin_table",
    stickers: [],
    ...overrides,
  };
}

function loadoutCosmetic(item, teams) {
  return cosmetic({ catalog_id: item.id, item_id: undefined, type: item.type, model: item.model,
    def_index: item.def, paint_index: item.index || 0, paint_wear: undefined, paint_seed: undefined,
    name_zh: item.nameZh, name_en: item.nameEn, image_url: `https://cdn.cstrike.app${item.image}`,
    rarity: item.rarity, observed_teams: teams });
}

describe("CosmeticsView", () => {
  test("keeps original-setting slots visible when cached analysis has no loadout evidence", () => {
    render(<CosmeticsView selectedPlayer={{ name: "JW", steamid: STEAM_ID }} locale="zh"
      workspace={{ cosmetics: { players: {} } }} />);
    for (const team of ["ct", "t"]) {
      const row = screen.getByTestId(`cosmetics-row-${team}`);
      expect(within(row).getByRole("button", { name: team === "ct" ? "CT 探员" : "T 探员" }).disabled).toBe(true);
      expect(within(row).getByRole("button", { name: `${team.toUpperCase()} 音乐盒` }).disabled).toBe(true);
      expect(within(row).getAllByText("沿用 Demo 原设置")).toHaveLength(2);
    }
    fireEvent.click(screen.getByTestId("cosmetics-customize"));
    expect(screen.getByRole("button", { name: "T 探员" }).disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "T 探员" }));
    expect(screen.queryByRole("button", { name: loadoutCandidates("agent_ct")[0].nameZh })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  test("each team keeps its agent and music kit at the end of the same item grid", () => {
    const agentT = loadoutCosmetic(loadoutCandidates("agent_t")[0], ["t"]);
    const agentCt = loadoutCosmetic(loadoutCandidates("agent_ct")[0], ["ct"]);
    const music = loadoutCosmetic(loadoutCandidates("music_kit")[0], ["t", "ct"]);
    render(<CosmeticsView selectedPlayer={{ name: "JW", steamid: STEAM_ID }} locale="zh"
      onlineAssetsEnabled workspace={{ cosmetics: { players: { [STEAM_ID]: [agentT, music, cosmetic({ item_id: 10, type: "weapon", model: "ak47", def_index: 7, name_zh: "AK 原皮" }), agentCt] } } }} />);
    expect(screen.queryByRole("heading", { name: "探员与音乐盒" })).toBeNull();
    expect(screen.queryByTestId("player-loadout-editor")).toBeNull();
    const checkOrder = () => {
      for (const team of ["ct", "t"]) {
        const row = screen.getByTestId(`cosmetics-row-${team}`);
        const cards = [...row.querySelectorAll("[data-cosmetic-card], [data-loadout-slot]")];
        expect(cards.slice(-2).map(card => card.getAttribute("data-loadout-slot"))).toEqual([`agent_${team}`, `music_kit_${team}`]);
        expect(within(cards.at(-2)).getByRole("img").getAttribute("src")).toContain((team === "ct" ? agentCt : agentT).image_url);
        expect(within(cards.at(-1)).getByRole("img").getAttribute("src")).toContain(music.image_url);
        expect(cards.at(-1).querySelector("[data-cosmetic-rarity-rail]")).toBeTruthy();
        expect(row.textContent).not.toContain("沿用 Demo 原设置");
        expect(within(row).queryByRole("button", { name: team === "ct" ? "T 探员" : "CT 探员" })).toBeNull();
        expect(cards.at(-1).parentElement.closest(".grid")).toBe(cards[0].parentElement.closest(".grid"));
      }
    };
    checkOrder();
    fireEvent.click(screen.getByTestId("cosmetics-customize"));
    checkOrder();
    const ct = screen.getByTestId("cosmetics-row-ct");
    const replacement = loadoutCandidates("agent_ct")[1];
    fireEvent.click(ct.querySelector('[data-loadout-slot="agent_ct"]'));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: replacement.nameZh }));
    expect(within(ct.querySelector('[data-loadout-slot="agent_ct"]')).getByRole("img").getAttribute("src")).toContain(replacement.image);
    fireEvent.click(ct.querySelector('[data-loadout-slot="agent_ct"]'));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "沿用 Demo 原设置" }));
    checkOrder();
  });

  test("agent and per-side music keep original-to-replacement labels after save and reopen", async () => {
    const agent = loadoutCosmetic(loadoutCandidates("agent_ct")[0], ["ct"]);
    const music = loadoutCosmetic(loadoutCandidates("music_kit").find(row => row.index === 3), ["t", "ct"]);
    const ctAgent = loadoutCandidates("agent_ct")[1];
    const ctKit = loadoutCandidates("music_kit").find(row => row.index === 4);
    const tKit = loadoutCandidates("music_kit").find(row => row.index === 5);
    const originals = { agent_ct: [agent], agent_t: [], music_kit_ct: [music], music_kit_t: [music] };
    const loadout = { agent_ct: ctAgent.def, music_kit_ct: ctKit.index, music_kit_t: tKit.index };
    const plan = { player_loadout: loadout, player_loadout_originals: originals, items: [] };
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: null });
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan, succeeded: [], failed: [] });
    const props = { demoId: 42, selectedPlayer: { name: "JW", steamid: STEAM_ID }, locale: "zh" };
    const workspace = { cosmetics: { players: { [STEAM_ID]: [agent, music] } } };
    const first = render(<CosmeticsView {...props} workspace={workspace} />);
    await waitFor(() => expect(loadCustomSkinPlan).toHaveBeenCalled());
    fireEvent.click(screen.getByTestId("cosmetics-customize"));
    const choose = (team, field, item) => {
      fireEvent.click(screen.getByTestId(`cosmetics-row-${team}`).querySelector(`[data-loadout-slot="${field}"]`));
      fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: item.nameZh }));
    };
    choose("ct", "music_kit_ct", ctKit);
    choose("t", "music_kit_t", tKit);
    choose("ct", "agent_ct", ctAgent);
    const checkLabels = () => {
      for (const [team, field, original, replacement] of [["ct", "agent_ct", agent, ctAgent],
        ["ct", "music_kit_ct", music, ctKit], ["t", "music_kit_t", music, tKit]]) {
        const card = screen.getByTestId(`cosmetics-row-${team}`).querySelector(`[data-loadout-slot="${field}"]`);
        expect(card.textContent).toContain(original.name_zh.split("|").at(-1).trim());
        expect(card.textContent).toContain(replacement.nameZh);
      }
    };
    checkLabels();
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));
    await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenLastCalledWith(expect.objectContaining({ playerLoadout: loadout, replacements: {} })));
    await waitFor(() => expect(screen.getByTestId("cosmetics-customize")).toBeTruthy());
    checkLabels();
    first.unmount();
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan });
    render(<CosmeticsView {...props} workspace={{ cosmetics: { players: { [STEAM_ID]: [
      loadoutCosmetic(ctAgent, ["ct"]), loadoutCosmetic(ctKit, ["ct"]), loadoutCosmetic(tKit, ["t"]),
    ] } } }} />);
    await waitFor(checkLabels);
  });

  test("shows only the selected player's evidence-owned inventory in CT/T team rows", () => {
    const { container } = render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({ custom_name: "全角，测试！" }),
                cosmetic({
                  catalog_id: 2002,
                  item_id: 53009600927,
                  type: "weapon",
                  model: "awp",
                  def_index: 9,
                  name_zh: "AWP | 九头金蛇",
                  name_en: "AWP | The Empress",
                }),
              ],
              76561198000000002: [cosmetic({ custom_name: "不属于 JW" })],
            },
          },
        }}
      />,
    );

    expect(screen.getAllByText("“全角，测试！”").length).toBeGreaterThan(0);
    expect(screen.getAllByText("AWP")).toHaveLength(2);
    expect(screen.getAllByText("九头金蛇")).toHaveLength(2);
    expect(screen.queryByText("“不属于 JW”")).toBeNull();
    expect(screen.getByTestId("cosmetics-row-ct")).toBeTruthy();
    expect(screen.getByTestId("cosmetics-row-t")).toBeTruthy();
    expect(screen.getByTestId("cosmetics-row-heading-ct").className).toContain("inline-flex");
    expect(screen.getByTestId("cosmetics-row-heading-ct").className).not.toContain("w-36");
    expect(screen.getByTestId("cosmetics-row-heading-ct").className).toContain("bg-cs2-cyan-surface");
    expect(screen.getByTestId("cosmetics-row-heading-t").className).toContain("bg-cs2-amber-surface");
    expect(screen.getByTestId("cosmetics-row-heading-ct").className).not.toContain("border-l-2");
    expect(screen.getByTestId("cosmetics-row-heading-t").className).not.toContain("border-l-2");
    expect(screen.getByTestId("cosmetics-row-heading-ct").className).not.toContain("bg-sky-500/10");
    expect(screen.getByTestId("cosmetics-row-heading-t").className).not.toContain("bg-amber-500/10");
    expect(screen.getByTestId("cosmetics-row-heading-ct").textContent).toBe("CT");
    expect(screen.getByTestId("cosmetics-row-heading-t").textContent).toBe("T");
    expect(screen.getByTestId("cosmetics-team-stack").className).toContain("space-y-[18px]");
    expect(screen.queryByTestId("cosmetics-team-tab-ct")).toBeNull();
    expect(screen.queryByTestId("cosmetics-team-tab-t")).toBeNull();
    // Both team sections show the evidence knife + AWP + natural glove placeholder.
    expect(container.querySelectorAll("[data-cosmetic-card]").length).toBe(6);
    for (const preview of container.querySelectorAll("[data-cosmetic-card] .cosmetic-preview-surface")) {
      expect(preview.className).toContain("rounded-[10px]");
    }
    for (const label of container.querySelectorAll("[data-cosmetic-card-label]")) {
      expect(label.className).not.toContain("min-h-8");
    }
    expect(container.querySelectorAll("[data-cosmetic-card] [data-cosmetic-rarity-rail]")).toHaveLength(6);
    expect(container.querySelectorAll("[data-cosmetic-card] [data-cosmetic-rarity-label]")).toHaveLength(0);
    for (const rail of container.querySelectorAll("[data-cosmetic-card] [data-cosmetic-rarity-rail]")) {
      expect(rail.className).toContain("left-0");
      expect(rail.className).not.toContain("right-0");
      expect(rail.className).toContain("bottom-0");
      expect(rail.className).toContain("h-[3px]");
      expect(rail.className).toContain("w-full");
      expect(rail.className).not.toContain("top-1/2");
      expect(rail.className).not.toContain("-translate-y-1/2");
      expect(rail.className).not.toContain("ring-white");
      expect(rail.className).not.toContain("border-white");
    }
  });

  test("renders CT then T rows from observed_teams and dual-team items appear in both", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({ item_id: 1, observed_teams: ["ct"], name_zh: "CT 刀" }),
                cosmetic({ item_id: 2, observed_teams: ["t"], type: "weapon", model: "ak47", def_index: 7, name_zh: "T AK" }),
                cosmetic({ item_id: 3, observed_teams: ["ct", "t"], catalog_id: 2003, name_zh: "双阵营刀" }),
              ],
            },
          },
        }}
      />,
    );

    const ctRow = screen.getByTestId("cosmetics-row-ct");
    expect(within(ctRow).getByText(/★ CT 刀/)).toBeTruthy();
    expect(within(ctRow).getByText(/★ 双阵营刀/)).toBeTruthy();
    expect(within(ctRow).queryByText(/T AK/)).toBeNull();
    const tRow = screen.getByTestId("cosmetics-row-t");
    expect(within(tRow).getByText(/T AK/)).toBeTruthy();
    expect(within(tRow).getByText(/★ 双阵营刀/)).toBeTruthy();
    expect(within(tRow).queryByText(/★ CT 刀/)).toBeNull();
    expect(screen.getByTestId("cosmetics-row-ct")).toBeTruthy();
  });

  test("editing a shared item in T does not change or submit its CT slot", async () => {
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: null });

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [cosmetic({ item_id: 10, type: "weapon", model: "deagle", def_index: 1, name_zh: "共享沙鹰" })],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    const ctRow = screen.getByTestId("cosmetics-row-ct");
    const tRow = screen.getByTestId("cosmetics-row-t");
    fireEvent.click(within(tRow).getByRole("button", { name: /共享沙鹰/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    expect(within(tRow).getByText(/→\s*.+/)).toBeTruthy();
    expect(within(ctRow).queryByText(/→\s*.+/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i }));
    await waitFor(() => {
      const request = vi.mocked(saveCustomSkinPlan).mock.calls.at(-1)?.[0];
      expect(request.replacements).toHaveProperty("t:id:10");
      expect(request.replacements).not.toHaveProperty("ct:id:10");
      expect(request.originals["t:id:10"].observed_teams).toEqual(["t"]);
    });
  });

  test("preserves the selected side's unknown knife finish when both sides share one asset", async () => {
    const ct = cosmetic({ item_id: 10, observed_teams: ["ct"], def_index: 515, paint_index: 568,
      name_zh: "蝴蝶刀 | 伽玛多普勒", name_en: "Butterfly Knife | Gamma Doppler" });
    const t = cosmetic({ item_id: 10, observed_teams: ["t"], def_index: 508, paint_index: 9999,
      name_zh: "M9 刺刀", name_en: "M9 Bayonet", catalog_exact: false, finish_known: false,
      catalog_id: 0, image_url: "https://cdn.cstrike.app/images/m9.webp" });
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: null });
    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [ct, t] } } }}
        onlineAssetsEnabled
      />,
    );
    const ctRow = screen.getByTestId("cosmetics-row-ct");
    const tRow = screen.getByTestId("cosmetics-row-t");
    expect(within(ctRow).getByRole("button", { name: /蝴蝶刀/ })).toBeTruthy();
    const knife = within(tRow).getByRole("button", { name: /M9 刺刀.*未知涂装 #9999/ });
    expect(within(knife).getByRole("img").getAttribute("src")).toBe(t.image_url);
    fireEvent.pointerEnter(knife);
    const hover = within(screen.getByRole("tooltip"));
    expect(hover.getByText("9999")).toBeTruthy();
    expect(hover.getByText(/未收录|missing from the catalog/i)).toBeTruthy();
    fireEvent.pointerLeave(knife);
    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(knife);
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    expect(within(ctRow).queryByText(/→/)).toBeNull();
    expect(within(tRow).getByText(/未知涂装 #9999/)).toBeTruthy();
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));
    await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenCalledWith(expect.objectContaining({
      replacements: { "t:id:10": expect.objectContaining({ type: "melee" }) },
      originals: { "t:id:10": expect.objectContaining({
        item_id: 10, def_index: 508, paint_index: 9999, finish_known: false, observed_teams: ["t"],
      }) },
    })));
  });

  test("reopens a CT knife plan without covering the T finish on the same asset", async () => {
    const t = cosmetic({ item_id: 10, observed_teams: ["t"], paint_index: 1478, catalog_id: 0,
      catalog_exact: false, finish_known: true, name_zh: "M9 刺刀 | 森林 DDPAT" });
    const ct = cosmetic({ item_id: 10, observed_teams: ["ct"], def_index: 515, paint_index: 568,
      name_zh: "蝴蝶刀 | 伽玛多普勒" });
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: { items: [{
      slot_key: "ct:id:10", original: { ...t, observed_teams: ["ct"] }, replacement: ct,
    }] } });
    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [t, ct] } } }}
      />,
    );
    const ctRow = within(screen.getByTestId("cosmetics-row-ct"));
    const tRow = within(screen.getByTestId("cosmetics-row-t"));
    await ctRow.findByText(/→.*蝴蝶刀.*伽玛多普勒/);
    expect(ctRow.getByText("森林 DDPAT")).toBeTruthy();
    expect(tRow.queryByText(/→|蝴蝶刀|未知涂装/)).toBeNull();
    fireEvent.pointerEnter(tRow.getByRole("button", { name: /森林 DDPAT/ }));
    expect(within(screen.getByRole("tooltip")).getByText("1478")).toBeTruthy();
  });

  test.each([
    { type: "weapon", model: "deagle", def_index: 1, name_zh: "沙漠之鹰" },
    { type: "glove", model: "sporty_gloves", def_index: 5030, name_zh: "运动手套" },
  ])("can replace and restore an unlisted $type without changing the other side", async (base) => {
    const original = cosmetic({ ...base, item_id: 11, observed_teams: ["t"], paint_index: 99999,
      catalog_id: 0, catalog_exact: false, finish_known: false, paint_seed: 987, paint_wear: 0.314159 });
    const ct = { ...original, observed_teams: ["ct"], paint_index: 99998 };
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: null });
    render(<CosmeticsView demoId={42} selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
      workspace={{ cosmetics: { players: { [STEAM_ID]: [ct, original] } } }} />);
    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    const t = within(screen.getByTestId("cosmetics-row-t"));
    const card = t.getByRole("button", { name: /未知涂装 #99999/ });
    expect(card.textContent).toContain(base.name_zh);
    fireEvent.click(card);
    expect(screen.queryByRole("button", { name: /编辑当前武器贴纸|Edit current weapon stickers/ })).toBeNull();
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    expect(t.getByText(/→/)).toBeTruthy();
    expect(within(screen.getByTestId("cosmetics-row-ct")).getByText(/未知涂装 #99998/)).toBeTruthy();
    fireEvent.click(t.getByTestId("cosmetics-clear-replacement"));
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));
    await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenCalledWith(expect.objectContaining({
      replacements: { "t:id:11": expect.objectContaining({ ...base, paint_index: 99999, paint_seed: 987, paint_wear: 0.314159 }) },
      originals: { "t:id:11": expect.objectContaining({ item_id: 11, observed_teams: ["t"], paint_index: 99999 }) },
    })));
  });

  test("edits and restores the original glove slot once after re-analysis assigns a synthetic ID", async () => {
    const original = cosmetic({ item_id: 91, type: "glove", def_index: 4725, paint_index: 99999,
      catalog_id: 0, catalog_exact: false, finish_known: false, name_zh: "狂牙手套", observed_teams: ["ct"] });
    const applied = cosmetic({ item_id: "9007199254740997", type: "glove", def_index: 5030,
      paint_index: 10019, paint_seed: 12, paint_wear: 0.1, name_zh: "运动手套 | 干旱", observed_teams: ["ct"] });
    const t = { ...original, paint_index: 88888, observed_teams: ["t"] };
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: { items: [
      { slot_key: "ct:id:91", original, replacement: applied },
      // An old plan could also contain the cache-only visible slot.
      { slot_key: "ct:id:9007199254740997", original, replacement: applied },
    ] } });
    render(<CosmeticsView demoId={42} selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
      workspace={{ cosmetics: { players: { [STEAM_ID]: [t, applied] } } }} />);
    const ct = within(screen.getByTestId("cosmetics-row-ct"));
    await ct.findByText(/→.*干旱/);
    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(ct.getByRole("button", { name: /未知涂装 #99999/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    fireEvent.click(ct.getByTestId("cosmetics-clear-replacement"));
    expect(ct.queryByText(/→/)).toBeNull();
    expect(within(screen.getByTestId("cosmetics-row-t")).getByText(/未知涂装 #88888/)).toBeTruthy();
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));
    await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenCalledWith(expect.objectContaining({
      replacements: { "ct:id:91": expect.objectContaining({ def_index: 4725, paint_index: 99999 }) },
      originals: { "ct:id:91": expect.objectContaining({ item_id: 91, observed_teams: ["ct"] }) },
    })));
  });

  test("replaces evidence count with customize entry and removes card team dots", () => {
    const { container } = render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic()] } } }}
      />,
    );

    const customizeButton = screen.getByRole("button", { name: /自定义饰品|Customize skins/i });
    expect(customizeButton.className).toContain("rounded-md");
    expect(customizeButton.className).toContain("border-cs2-accent/60");
    expect(screen.getByTestId("cosmetics-customize-icon").className.baseVal).toContain("text-cs2-accent");
    expect(screen.queryByText(/2 items|2 件饰品/)).toBeNull();
    for (const card of container.querySelectorAll("[data-cosmetic-card]")) {
      expect(within(card).queryByLabelText(/Equipped-team|装备阵营/)).toBeNull();
    }

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    const saveButton = screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i });
    expect(saveButton.className).toContain("rounded-md");
    expect(saveButton.className).toContain("bg-cs2-accent");
    expect(screen.getByTestId("cosmetics-save-plan-icon")).toBeTruthy();
    const cancelButton = screen.getByRole("button", { name: /^取消$|^Cancel$/ });
    expect(cancelButton.className).toContain("rounded-md");
    expect(cancelButton.className).toContain("bg-cs2-bg-input");
    expect(screen.getByTestId("cosmetics-cancel-icon")).toBeTruthy();
  });

  test("one-click applies the saved workshop plan to matching custom cosmetic slots", async () => {
    const replacement = {
      catalog_id: 9009,
      def_index: 9,
      paint_index: 344,
      paint_seed: 777,
      paint_wear: 0.42,
      type: "weapon",
      model: "awp",
      name_zh: "AWP | 九头金蛇",
      name_en: "AWP | Dragon Lore",
      rarity: "#eb4b4b",
    };
    const trainingReplacement = {
      ...replacement,
      catalog_id: 9010,
      paint_index: 279,
      paint_seed: 12,
      paint_wear: 0.15,
      name_zh: "AWP | 无畏战神",
      name_en: "AWP | Asiimov",
    };
    localStorage.setItem("cs2-insight:cosmetics-workshop-plan:v1", JSON.stringify([
      {
        id: "plan-2",
        name: "比赛方案",
        selections: { ct: { "weapon:awp": replacement }, t: {} },
      },
    ]));
    vi.mocked(loadCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: null });
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      succeeded: [],
      failed: [],
      plan: {
        steamid: STEAM_ID,
        items: [{
          slot_key: "ct:id:27",
          original: cosmetic({ item_id: 27, type: "weapon", model: "awp", def_index: 9, observed_teams: ["ct"] }),
          replacement,
        }],
      },
    });

    try {
      render(
        <CosmeticsView
          demoId={42}
          selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
          workspace={{
            cosmetics: {
              players: {
                [STEAM_ID]: [cosmetic({
                  item_id: 27,
                  type: "weapon",
                  model: "awp",
                  def_index: 9,
                  name_zh: "AWP | 二西莫夫",
                  observed_teams: ["ct"],
                })],
              },
            },
          }}
          onlineAssetsEnabled
        />,
      );

      await waitFor(() => expect(loadCustomSkinPlan).toHaveBeenCalled());
      fireEvent.click(screen.getByTestId("cosmetics-customize"));
      const applyButton = screen.getByTestId("cosmetics-apply-workshop-scheme");
      expect(applyButton.disabled).toBe(false);
      expect(applyButton.title).toMatch(/选择工坊方案|Choose workshop plan/);
      fireEvent.click(applyButton);
      expect(saveCustomSkinPlan).not.toHaveBeenCalled();

      const picker = screen.getByRole("dialog");
      expect(within(picker).getByRole("heading", { name: /选择饰品工坊方案|Choose a Cosmetics Workshop plan/ })).toBeTruthy();
      expect(within(picker).queryByRole("button", { name: /训练方案/ })).toBeNull();
      const matchPlan = within(picker).getByRole("button", { name: /比赛方案/ });
      fireEvent.click(matchPlan);
      expect(matchPlan.getAttribute("aria-pressed")).toBe("true");
      expect(within(picker).getByText("九头金蛇")).toBeTruthy();
      expect(within(picker).getByText(/^(磨损|Wear) 0\.420000$/)).toBeTruthy();
      expect(within(picker).getByText(/^(模板|Seed) 777$/)).toBeTruthy();
      fireEvent.click(within(picker).getByTestId("cosmetics-confirm-workshop-scheme"));

      await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenCalled());
      const request = vi.mocked(saveCustomSkinPlan).mock.calls.at(-1)[0];
      expect(request.replacements["ct:id:27"]).toMatchObject({
        paint_index: 344,
        paint_seed: 777,
        paint_wear: 0.42,
      });
      expect(request.replacements).not.toHaveProperty("t:id:27");
      expect(request.originals["ct:id:27"].observed_teams).toEqual(["ct"]);
    } finally {
      localStorage.removeItem("cs2-insight:cosmetics-workshop-plan:v1");
    }
  });

  test("opens item details on click", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ custom_name: "Lᵒᵛᵉᵧₒᵤ 玫瑰の吻" })] } } }}
        onlineAssetsEnabled
      />,
    );

    const card = screen.getAllByRole("button", { name: "Lᵒᵛᵉᵧₒᵤ 玫瑰の吻" })[0];
    fireEvent.contextMenu(card, { clientX: 30, clientY: 40 });
    expect(screen.queryByRole("menu")).toBeNull();

    fireEvent.click(card);
    const dialog = screen.getByRole("dialog");
    expect(dialog.className).toContain("absolute");
    expect(dialog.className).not.toContain("fixed");
    expect(within(dialog).getAllByText("Lᵒᵛᵉᵧₒᵤ 玫瑰の吻").length).toBeGreaterThan(0);
    expect(within(dialog).getByText("53009600926")).toBeTruthy();
    const detailRarity = dialog.querySelector("[data-cosmetic-detail-rarity-label]");
    expect(detailRarity?.textContent).toBeTruthy();
    expect(detailRarity?.style.color).not.toBe("");
    expect(dialog.querySelector("[data-cosmetic-rarity-rail]")).toBeNull();
    expect(within(dialog).queryByText(/Demo 没有提供可归属的贴纸数据|no attributable sticker data/i)).toBeNull();
    expect(dialog.textContent).not.toContain("OriginalOwner");
  });

  test("launches the generated inspect URL through Steam instead of exposing a copy action", async () => {
    launchCs2InspectOnHostMock.mockReset();
    launchCs2InspectOnHostMock.mockResolvedValueOnce({ ok: true });
    desktopBridgeMock.openExternal.mockReset();
    desktopBridgeMock.writeClipboardText.mockReset();
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ catalog_id: 1376, base_catalog_id: 42 })] } } }}
      />,
    );

    fireEvent.click(screen.getAllByRole("button", { name: /★ M9 刺刀/ })[0]);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: /3D 检视|3D Inspect|Inspect in 3D/i })).toBeTruthy();
    expect(within(dialog).queryByRole("button", { name: /复制检视 URL|Copy inspect URL/i })).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: /游戏内检视|Inspect in Game/i }));

    await waitFor(() => expect(launchCs2InspectOnHostMock).toHaveBeenCalledTimes(1));
    expect(launchCs2InspectOnHostMock.mock.calls[0][0]).toMatch(/^[0-9A-F]+$/);
    expect(desktopBridgeMock.openExternal).not.toHaveBeenCalled();
    expect(desktopBridgeMock.writeClipboardText).not.toHaveBeenCalled();
    expect(await within(dialog).findByText(/已通过 Steam 拉起 CS2 检视|launched through Steam/i)).toBeTruthy();
  });

  test("reports a game-inspect failure when both Steam launch and clipboard fallback fail", async () => {
    launchCs2InspectOnHostMock.mockReset();
    launchCs2InspectOnHostMock.mockRejectedValueOnce(new Error("host launch unavailable"));
    desktopBridgeMock.openExternal.mockReset();
    desktopBridgeMock.openExternal.mockRejectedValueOnce(new Error("Steam unavailable"));
    desktopBridgeMock.writeClipboardText.mockReset();
    desktopBridgeMock.writeClipboardText.mockRejectedValueOnce(new Error("clipboard denied"));
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ catalog_id: 1376, base_catalog_id: 42 })] } } }}
      />,
    );

    fireEvent.click(screen.getAllByRole("button", { name: /★ M9 刺刀/ })[0]);
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /游戏内检视|Inspect in Game/i }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toMatch(/无法启动 CS2 检视|Could not launch CS2 inspection/i);
  });

  test("uses a flat background for the item detail preview", () => {
    const { container } = render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic()] } } }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getAllByRole("button", { name: /★ M9 刺刀/ })[0]);
    const preview = container.querySelector("[data-cosmetic-detail-preview]");
    expect(preview).toBeTruthy();
    expect(preview.className).not.toContain("cosmetic-preview-surface");
  });

  test("shows missing sticker evidence only for guns, not knives or gloves", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ type: "weapon", model: "ak47", def_index: 7, name_zh: "AK原皮" })] } } }}
      />,
    );

    fireEvent.click(screen.getAllByRole("button", { name: /AK原皮/ })[0]);
    expect(within(screen.getByRole("dialog")).getByText(/Demo 没有提供可归属的贴纸数据|no attributable sticker data/i)).toBeTruthy();
  });

  test("opens the hosted viewer without its light backdrop", () => {
    const { container } = render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic()] } } }}
        onlineAssetsEnabled
      />,
    );

    const card = screen.getAllByRole("button", { name: /★ M9 刺刀/ })[0];
    fireEvent.click(card);
    fireEvent.click(container.querySelector("[data-cosmetic-open-3d]"));

    const frame = container.querySelector("[data-cosmetic-inspect-stage] iframe");
    expect(new URL(frame.getAttribute("src")).searchParams.get("bg")).toBe("0");
    expect(container.querySelector("[data-cosmetic-inspect-stage]")).toBeTruthy();
  });

  test("shows seed, wear, asset id and custom name in the hover information card", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ custom_name: "玫瑰の吻", ownership_evidence: "active_weapon_original_owner" })] } } }}
      />,
    );

    fireEvent.pointerEnter(screen.getAllByRole("button", { name: "玫瑰の吻" })[0]);
    const tooltip = screen.getByRole("tooltip");
    expect(within(tooltip).getByText("“玫瑰の吻”")).toBeTruthy();
    expect(within(tooltip).getByText("80")).toBeTruthy();
    expect(within(tooltip).getByText("0.016897")).toBeTruthy();
    expect(within(tooltip).getByText("53009600926")).toBeTruthy();
    expect(tooltip.textContent).not.toContain("OriginalOwner");
  });

  test("resolves the selected player against the workspace roster before reading cosmetics", () => {
    const currentSteamId = "76561198000000002";
    render(
      <CosmeticsView
        selectedPlayer={{ name: "magixx", steamid64: STEAM_ID }}
        workspace={{
          players: [{ name: "magixx", steam_id64: currentSteamId }],
          cosmetics: {
            players: {
              [STEAM_ID]: [cosmetic({ name_zh: "错误归属的刀", item_id: 1 })],
              [currentSteamId]: [cosmetic({ name_zh: "正确归属的刀", item_id: 2 })],
            },
          },
        }}
      />,
    );

    expect(screen.getAllByText(/★ 正确归属的刀/).length).toBeGreaterThan(0);
    expect(screen.queryByText("★ 错误归属的刀")).toBeNull();
    expect(screen.queryByText("错误归属的刀")).toBeNull();
  });

  test("shows original agent and music-kit records in their team rows and omits C4", () => {
    const { container } = render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({ catalog_id: 8666, item_id: undefined, def_index: 4736, paint_index: 0, type: "agent", name_zh: "探员 | 血腥达里尔爵士（沉默）", paint_seed: undefined, paint_wear: undefined }),
                cosmetic({ catalog_id: 12000, item_id: undefined, def_index: 1314, paint_index: 76, type: "musickit", name_zh: "音乐盒 | Under Bright Lights", paint_seed: undefined, paint_wear: undefined }),
                cosmetic({ catalog_id: 49, item_id: undefined, def_index: 49, paint_index: 0, type: "utility", model: "c4", name_zh: "C4 炸弹", paint_seed: undefined, paint_wear: undefined }),
              ],
            },
          },
        }}
      />,
    );

    expect(screen.getAllByRole("button", { name: /血腥达里尔爵士（沉默）/ })).toHaveLength(2);
    expect(screen.queryByTestId("player-loadout-editor")).toBeNull();
    expect(screen.getByTestId("player-loadout-slots-ct")).toBeTruthy();
    expect(screen.getByTestId("player-loadout-slots-t")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Under Bright Lights/ })).toHaveLength(2);
    expect(screen.queryByText("C4 炸弹")).toBeNull();
    expect(container.querySelectorAll("[data-cosmetic-card]").length).toBe(8);
  });

  test("custom mode retains original agents while opening the weapon picker", async () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({ item_id: 10, type: "weapon", model: "ak47", def_index: 7, observed_teams: ["t"], name_zh: "AK原皮" }),
                cosmetic({ item_id: 11, type: "agent", observed_teams: ["t"], name_zh: "探员甲", paint_wear: undefined, paint_seed: undefined }),
              ],
            },
          },
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    expect(screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i })).toBeTruthy();

    expect(screen.getByRole("button", { name: "探员甲" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    expect(screen.getByPlaceholderText(/搜索皮肤|Search skins/i)).toBeTruthy();
  });

  test("cancel discards local replacements; save posts plan with demoId and returns to browse", async () => {
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockClear();

    const { container } = render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                  paint_wear: 0.1,
                  paint_seed: 1,
                  image_url: "https://cdn.cstrike.app/images/weapon_ak47_4797ec49.webp",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));

    const candidates = screen.getByTestId("skin-candidate-list");
    const first = within(candidates).getAllByRole("button")[0];
    const replacementSrc = within(first).getByRole("img").getAttribute("src");
    fireEvent.click(first);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    expect(screen.getByText(/→\s*.+/)).toBeTruthy();
    const cardImg = within(screen.getByRole("button", { name: /AK原皮/ })).getByRole("img");
    const cardSrc = cardImg.getAttribute("src") || "";
    expect(cardSrc.replace(/_(light|medium|heavy)\.webp/i, ".webp")).toBe(
      String(replacementSrc || "").replace(/_(light|medium|heavy)\.webp/i, ".webp"),
    );
    expect(cardSrc).not.toContain("weapon_ak47_4797ec49");

    fireEvent.click(screen.getByRole("button", { name: /^取消$|^Cancel$/ }));
    expect(screen.getByRole("button", { name: /自定义饰品|Customize skins/i })).toBeTruthy();
    expect(screen.queryByText(/→\s*.+/)).toBeNull();
    expect(
      within(screen.getByRole("button", { name: /AK原皮/ })).getByRole("img").getAttribute("src"),
    ).toContain("weapon_ak47_4797ec49");

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    fireEvent.click(screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i }));

    await waitFor(() => {
      expect(saveCustomSkinPlan).toHaveBeenCalledWith({
        demoId: 42,
        steamid: STEAM_ID,
        replacements: expect.objectContaining({
          "t:id:10": expect.objectContaining({ catalog_id: expect.any(Number) }),
        }),
        originals: expect.objectContaining({
          "t:id:10": expect.objectContaining({ name_zh: "AK原皮", observed_teams: ["t"] }),
        }),
      });
    });
    expect(screen.getByRole("button", { name: /自定义饰品|Customize skins/i })).toBeTruthy();
    expect(screen.getByText(/自定义皮肤方案已保存|Custom skin plan saved/i)).toBeTruthy();
    expect(container.querySelectorAll("[data-cosmetic-card]").length).toBeGreaterThan(0);
  });

  test("ignores a save result from the previous demo after switching a batch with the same player", async () => {
    let resolveSave;
    vi.mocked(loadCustomSkinPlan).mockResolvedValue({ ok: true, plan: null });
    vi.mocked(saveCustomSkinPlan).mockImplementationOnce(() => new Promise((resolve) => {
      resolveSave = resolve;
    }));
    const workspace = {
      cosmetics: {
        players: {
          [STEAM_ID]: [
            cosmetic({
              item_id: 10,
              type: "weapon",
              model: "ak47",
              def_index: 7,
              observed_teams: ["t"],
              name_zh: "AK原皮",
            }),
          ],
        },
      },
    };

    const { rerender } = render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={workspace}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));

    await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenCalledWith(
      expect.objectContaining({ demoId: 42, steamid: STEAM_ID }),
    ));

    rerender(
      <CosmeticsView
        demoId={43}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={workspace}
      />,
    );
    await waitFor(() => {
      expect(loadCustomSkinPlan).toHaveBeenCalledWith({ demoId: 43, steamid: STEAM_ID });
      expect(screen.queryByText(/→\s*.+/)).toBeNull();
    });

    resolveSave({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [{
          slot_key: "t:id:10",
          replacement: {
            catalog_id: 4797,
            def_index: 7,
            paint_index: 340,
            name_zh: "AK-47 | 迟到的红线",
            name_en: "AK-47 | Late Redline",
          },
        }],
      },
      succeeded: [],
      failed: [],
    });

    await waitFor(() => {
      expect(screen.queryByText(/迟到的红线|Late Redline/)).toBeNull();
      expect(screen.queryByText(/→\s*.+/)).toBeNull();
    });
  });

  test("custom mode shows clear-X on replaced cards and restore posts original on save", async () => {
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockClear();

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                  paint_index: 282,
                  paint_wear: 0.1,
                  paint_seed: 1,
                  image_url: "https://cdn.cstrike.app/images/weapon_ak47_4797ec49.webp",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    expect(screen.getByText(/→\s*.+/)).toBeTruthy();
    const clear = screen.getByTestId("cosmetics-clear-replacement");
    fireEvent.click(clear);
    expect(screen.queryByText(/→\s*.+/)).toBeNull();
    expect(screen.queryByTestId("cosmetics-clear-replacement")).toBeNull();
    expect(
      within(screen.getByRole("button", { name: /AK原皮/ })).getByRole("img").getAttribute("src"),
    ).toContain("weapon_ak47_4797ec49");

    fireEvent.click(screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i }));
    await waitFor(() => {
      expect(saveCustomSkinPlan).toHaveBeenCalledWith({
        demoId: 42,
        steamid: STEAM_ID,
        replacements: expect.objectContaining({
          "t:id:10": expect.objectContaining({
            paint_index: 282,
            paint_seed: 1,
            paint_wear: 0.1,
            name_zh: "AK原皮",
          }),
        }),
        originals: expect.objectContaining({
          "t:id:10": expect.objectContaining({ name_zh: "AK原皮", observed_teams: ["t"] }),
        }),
      });
    });
    const posted = vi.mocked(saveCustomSkinPlan).mock.calls.at(-1)?.[0]?.replacements?.["t:id:10"];
    expect(posted).not.toHaveProperty("restore");
  });

  test("second customize confirm keeps demo-original → new label (not new → new)", async () => {
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockClear();

    // Simulate inventory already rewritten to Wild Lotus after a prior save.
    const wildLotus = {
      catalog_id: 4797,
      def_index: 7,
      paint_index: 403,
      paint_wear: 0.07,
      paint_seed: 661,
      name_zh: "AK-47 | 野荷",
      name_en: "AK-47 | Wild Lotus",
      image_url: "https://cdn.cstrike.app/images/weapon_ak47_wildlotus.webp",
      type: "weapon",
      model: "ak47",
      rarity: "#eb4b4b",
    };
    const demoOriginal = {
      item_id: 10,
      def_index: 7,
      paint_index: 282,
      paint_seed: 1,
      paint_wear: 0.1,
      name_zh: "AK原皮",
      name_en: "AK Stock",
      image_url: "https://cdn.cstrike.app/images/weapon_ak47_4797ec49.webp",
      type: "weapon",
      model: "ak47",
    };

    vi.mocked(loadCustomSkinPlan).mockResolvedValue({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [{
          slot_key: "id:10",
          original: demoOriginal,
          replacement: wildLotus,
        }],
      },
    });
    vi.mocked(saveCustomSkinPlan).mockImplementation(async ({ originals }) => ({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [{
          slot_key: "id:10",
          original: originals?.["id:10"] || wildLotus,
          replacement: wildLotus,
        }],
      },
      succeeded: [{ item_id64: "10", slot_key: "id:10" }],
      failed: [],
    }));

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK-47 | 野荷",
                  paint_index: 403,
                  paint_wear: 0.07,
                  paint_seed: 661,
                  image_url: "https://cdn.cstrike.app/images/weapon_ak47_wildlotus.webp",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("→ AK-47 | 野荷")).toBeTruthy();
    });
    expect(screen.getByText("AK原皮")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    // Top label must stay demo original; never collapse to 野荷 → 野荷.
    const cardLabel = screen.getByRole("button", { name: /AK原皮/ }).querySelector("[data-cosmetic-card-label]");
    expect(cardLabel?.textContent).toContain("AK原皮");
    expect(cardLabel?.textContent).toMatch(/→/);
    expect(cardLabel?.textContent?.startsWith("AK-47 | 野荷")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i }));
    await waitFor(() => {
      expect(saveCustomSkinPlan).toHaveBeenCalledWith(
        expect.objectContaining({
          originals: expect.objectContaining({
            "t:id:10": expect.objectContaining({ name_zh: "AK原皮", paint_index: 282 }),
          }),
        }),
      );
    });
    expect(screen.getByText("AK原皮")).toBeTruthy();
  });

  test("shows saving loading state while save is in flight", async () => {
    let resolveSave;
    vi.mocked(saveCustomSkinPlan).mockImplementationOnce(
      () => new Promise((resolve) => {
        resolveSave = resolve;
      }),
    );

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));

    expect(screen.getAllByText(/正在保存自定义饰品方案|Saving custom skin plan/i).length).toBeGreaterThanOrEqual(1);
    const rewriteOverlay = screen.getByTestId("skin-rewrite-overlay");
    expect(rewriteOverlay.className).toContain("fixed");
    expect(rewriteOverlay.className).toContain("inset-0");
    expect(within(rewriteOverlay).getByText(/玩家 JW|Player JW/i)).toBeTruthy();
    expect(within(rewriteOverlay).getByTestId("skin-rewrite-operation").textContent).toMatch(/正在换|Applying/i);
    expect(within(rewriteOverlay).getByTestId("skin-rewrite-arrow")).toBeTruthy();
    expect(within(rewriteOverlay).getByRole("progressbar")).toBeTruthy();
    const saveButton = screen.getByTestId("cosmetics-save-plan");
    expect(saveButton.disabled).toBe(true);
    expect(saveButton.getAttribute("aria-busy")).toBe("true");

    resolveSave({
      ok: true,
      plan: {
        items: [{
          slot_key: "id:10",
          replacement: {
            catalog_id: 1,
            def_index: 7,
            paint_index: 1,
            paint_wear: 0.1,
            paint_seed: 1,
            name_zh: "AK新皮",
            name_en: "AK New",
            image_url: "",
            type: "weapon",
            model: "ak47",
          },
        }],
      },
      succeeded: [{
        item_id64: "10",
        slot_key: "id:10",
        original_name_zh: "AK原皮",
        original_name_en: "AK Stock",
        replacement_name_zh: "AK新皮",
        replacement_name_en: "AK New",
        name_zh: "AK新皮",
        name_en: "AK New",
      }],
      failed: [],
    });

    await waitFor(() => {
      expect(screen.getByText(/自定义皮肤方案已保存|Custom skin plan saved/i)).toBeTruthy();
    });
    expect(screen.queryByTestId("skin-rewrite-overlay")).toBeNull();
    expect(screen.getByTestId("cosmetics-save-result")).toBeTruthy();
  });

  test("explains when an incomplete demo cannot be safely rewritten", async () => {
    vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({
      ok: false,
      partial: false,
      plan: null,
      succeeded: [],
      failed: [],
      error_code: "COSMETICS_DEMO_INCOMPLETE_FOR_SKIN_REWRITE",
    });

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK-47",
                  name_en: "AK-47",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByTestId("cosmetics-customize"));
    fireEvent.click(screen.getByRole("button", { name: /AK-47/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));

    await waitFor(() => {
      expect(screen.getByText(/这个 Demo 文件结尾不完整|This demo is incomplete at the end/i)).toBeTruthy();
    });
    expect(screen.queryByText(/DEM_FileInfo/i)).toBeNull();
  });

  test("shows save result dialog listing succeeded and failed items", async () => {
    vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      partial: true,
      plan: {
        steamid: STEAM_ID,
        items: [{
          slot_key: "id:10",
          replacement: {
            catalog_id: 1,
            def_index: 7,
            paint_index: 1,
            paint_wear: 0.1,
            paint_seed: 1,
            name_zh: "AK新皮",
            name_en: "AK New",
            image_url: "",
            type: "weapon",
            model: "ak47",
          },
        }],
      },
      succeeded: [{
        item_id64: "10",
        slot_key: "id:10",
        original_name_zh: "AK原皮",
        original_name_en: "AK Stock",
        replacement_name_zh: "AK新皮",
        replacement_name_en: "AK New",
        name_zh: "AK新皮",
        name_en: "AK New",
      }],
      failed: [{
        item_id64: "11",
        slot_key: "id:11",
        original_name_zh: "默认刀",
        original_name_en: "Default Knife",
        replacement_name_zh: "刺刀 | 多普勒",
        replacement_name_en: "Bayonet | Doppler",
        name_zh: "刺刀 | 多普勒",
        name_en: "Bayonet | Doppler",
        error: "need a donor knife",
      }],
    });

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));

    await waitFor(() => {
      expect(screen.getByTestId("cosmetics-save-result")).toBeTruthy();
    });
    expect(screen.getByText(/部分饰品已保存|Some skins were saved/i)).toBeTruthy();
    const result = screen.getByTestId("cosmetics-save-result");
    expect(within(result).getByText("AK原皮")).toBeTruthy();
    expect(within(result).getByText("AK新皮")).toBeTruthy();
    expect(within(result).getByText("默认刀")).toBeTruthy();
    expect(within(result).getByText("刺刀 | 多普勒")).toBeTruthy();
    expect(within(result).getByText(/该饰品无法修改|could not be changed/i)).toBeTruthy();
    expect(within(result).queryByText(/need a donor knife/i)).toBeNull();
    fireEvent.click(screen.getByTestId("cosmetics-save-result-close"));
    await waitFor(() => {
      expect(screen.queryByTestId("cosmetics-save-result")).toBeNull();
    });
    // Succeeded overlays must stay visible without remounting / switching players.
    expect(screen.getByText(/→\s*AK新皮|AK新皮/)).toBeTruthy();
  });

  test("save result dialog enriches original names from inventory when API omits them", async () => {
    vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      partial: false,
      plan: {
        steamid: STEAM_ID,
        items: [{
          slot_key: "id:10",
          original: { name_zh: "AK原皮", name_en: "AK Stock", item_id: 10 },
          replacement: {
            catalog_id: 1,
            def_index: 7,
            paint_index: 1,
            paint_wear: 0.1,
            paint_seed: 1,
            name_zh: "AK新皮",
            name_en: "AK New",
            image_url: "",
            type: "weapon",
            model: "ak47",
          },
        }],
      },
      // Legacy API shape: only replacement-ish name_zh, no original_name_*.
      succeeded: [{ item_id64: "10", slot_key: "id:10", name_zh: "AK新皮", name_en: "AK New" }],
      failed: [],
    });

    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                  name_en: "AK Stock",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));
    fireEvent.click(screen.getByTestId("cosmetics-save-plan"));

    await waitFor(() => {
      expect(screen.getByTestId("cosmetics-save-result")).toBeTruthy();
    });
    const result = screen.getByTestId("cosmetics-save-result");
    expect(within(result).getByText("AK原皮")).toBeTruthy();
    expect(within(result).getByText("AK新皮")).toBeTruthy();
  });

  test("seeds local replacements from persisted custom-plan on mount", async () => {
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [
          {
            slot_key: "id:10",
            replacement: {
              catalog_id: 4797,
              def_index: 7,
              paint_index: 340,
              paint_wear: 0.01,
              paint_seed: 12,
              name_zh: "AK-47 | 红线",
              name_en: "AK-47 | Redline",
              image_url: "https://cdn.example/redline.webp",
            },
          },
        ],
      },
    });

    render(
      <CosmeticsView
        demoId={7}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                }),
              ],
            },
          },
        }}
      />,
    );

    await waitFor(() => {
      expect(loadCustomSkinPlan).toHaveBeenCalledWith({ demoId: 7, steamid: STEAM_ID });
    });

    await waitFor(() => {
      expect(screen.getByText(/→\s*.+/)).toBeTruthy();
    });
  });


  test("card label prefers plan original when inventory already matches replacement", async () => {
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [
          {
            slot_key: "id:25219118902",
            original: {
              type: "weapon",
              def_index: 60,
              paint_index: 100,
              name_zh: "M4A1消音版 | 二西莫夫",
              name_en: "M4A1-S | Asiimov",
              rarity: "#eb4b4b",
            },
            replacement: {
              type: "weapon",
              def_index: 60,
              paint_index: 984,
              name_zh: "M4A1消音版 | 印花集",
              name_en: "M4A1-S | Printstream",
              rarity: "#eb4b4b",
              image_url: "https://cdn.example/printstream.webp",
            },
          },
        ],
      },
    });

    render(
      <CosmeticsView
        demoId={8}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 25219118902,
                  type: "weapon",
                  model: "m4a1_silencer",
                  def_index: 60,
                  paint_index: 984,
                  observed_teams: ["ct"],
                  name_zh: "M4A1消音版 | 印花集",
                  name_en: "M4A1-S | Printstream",
                }),
              ],
            },
          },
        }}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/二西莫夫/)).toBeTruthy();
    });
    expect(screen.getByText(/→\s*M4A1消音版 \| 印花集/)).toBeTruthy();
  });

  test("keeps default T/CT glove originals after rewritten gloves are re-analyzed", async () => {
    const hedgeMaze = {
      catalog_id: 1718,
      type: "glove",
      def_index: 5030,
      paint_index: 10038,
      paint_seed: 0,
      paint_wear: 0.06,
      name_zh: "运动手套 | 树篱迷宫",
      name_en: "Sport Gloves | Hedge Maze",
      rarity: "#eb4b4b",
    };
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [
          {
            slot_key: "ct:placeholder:5029",
            original: {
              type: "glove",
              def_index: 5029,
              paint_index: 0,
              is_placeholder: true,
              observed_teams: ["ct"],
              name_zh: "默认反恐精英手套",
              name_en: "Default CT Gloves",
            },
            replacement: hedgeMaze,
          },
          {
            slot_key: "t:placeholder:5028",
            original: {
              type: "glove",
              def_index: 5028,
              paint_index: 0,
              is_placeholder: true,
              observed_teams: ["t"],
              name_zh: "默认T手套",
              name_en: "Default T Gloves",
            },
            replacement: hedgeMaze,
          },
        ],
      },
    });

    render(
      <CosmeticsView
        demoId={10}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  ...hedgeMaze,
                  item_id: 9001,
                  observed_teams: ["ct"],
                  custom_name: "CS2 INSIGHT AGENT",
                }),
                cosmetic({
                  ...hedgeMaze,
                  item_id: 9002,
                  observed_teams: ["t"],
                  custom_name: "CS2 INSIGHT AGENT",
                }),
              ],
            },
          },
        }}
      />,
    );

    await waitFor(() => {
      const ctRow = screen.getByTestId("cosmetics-row-ct");
      const tRow = screen.getByTestId("cosmetics-row-t");
      expect(within(ctRow).getByText("默认反恐精英手套")).toBeTruthy();
      expect(within(ctRow).getByText(/→\s*运动手套 \| 树篱迷宫/)).toBeTruthy();
      expect(within(tRow).getByText("默认T手套")).toBeTruthy();
      expect(within(tRow).getByText(/→\s*运动手套 \| 树篱迷宫/)).toBeTruthy();
      expect(screen.queryByText(/CS2 INSIGHT AGENT/)).toBeNull();
    });
  });

  test("keeps zero-id Deagle and owned glove originals after synthetic IDs are re-analyzed", async () => {
    const hypnotic = {
      catalog_id: 69,
      type: "weapon",
      model: "deagle",
      def_index: 1,
      paint_index: 61,
      paint_seed: 0,
      paint_wear: 0,
      name_zh: "沙漠之鹰 | 蛊惑之色",
      name_en: "Desert Eagle | Hypnotic",
      rarity: "#d32ce6",
    };
    const arid = {
      catalog_id: 1716,
      type: "glove",
      model: "sporty_gloves",
      def_index: 5030,
      paint_index: 10019,
      paint_seed: 0,
      paint_wear: 0.06,
      name_zh: "运动手套 | 干旱",
      name_en: "Sport Gloves | Arid",
      rarity: "#eb4b4b",
    };
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [
          {
            slot_key: "ct:def:1:0:0:0",
            original: {
              catalog_id: 0,
              type: "weapon",
              model: "deagle",
              def_index: 1,
              paint_index: 0,
              paint_seed: 0,
              paint_wear: 0,
              observed_teams: ["ct"],
              name_zh: "沙漠之鹰",
              name_en: "Desert Eagle",
            },
            replacement: hypnotic,
          },
          {
            slot_key: "ct:id:53188157085",
            original: {
              catalog_id: 1710,
              item_id: 53188157085,
              type: "glove",
              model: "studded_brokenfang_gloves",
              def_index: 4725,
              paint_index: 10088,
              paint_seed: 36,
              paint_wear: 0.142666,
              observed_teams: ["ct"],
              name_zh: "狂牙手套 | 精神错乱",
              name_en: "Broken Fang Gloves | Unhinged",
            },
            replacement: arid,
          },
        ],
      },
    });

    render(
      <CosmeticsView
        demoId={11}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        locale="en"
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                // The original owned glove remains as provenance but is no
                // longer visible on either side after materialization.
                cosmetic({
                  catalog_id: 1710,
                  item_id: 53188157085,
                  type: "glove",
                  model: "studded_brokenfang_gloves",
                  def_index: 4725,
                  paint_index: 10088,
                  observed_teams: [],
                  name_en: "Broken Fang Gloves | Unhinged",
                }),
                cosmetic({
                  ...hypnotic,
                  item_id: 9101,
                  observed_teams: ["ct"],
                  custom_name: "CS2 INSIGHT AGENT",
                }),
                cosmetic({
                  ...arid,
                  item_id: 9102,
                  observed_teams: ["ct"],
                  custom_name: "CS2 INSIGHT AGENT",
                }),
              ],
            },
          },
        }}
      />,
    );

    await waitFor(() => {
      const ctRow = screen.getByTestId("cosmetics-row-ct");
      expect(within(ctRow).getByText("Desert Eagle")).toBeTruthy();
      expect(within(ctRow).getByText(/Hypnotic/)).toBeTruthy();
      expect(within(ctRow).getByText(/Broken Fang Gloves/)).toBeTruthy();
      expect(within(ctRow).getByText(/Sport Gloves \| Arid/)).toBeTruthy();
      expect(screen.queryByText(/CS2 INSIGHT AGENT/)).toBeNull();
    });
  });

  test("hover shows replaced knife instead of unfinished original", async () => {
    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [
          {
            slot_key: "id:47420920830",
            original: {
              type: "melee",
              def_index: 512,
              paint_index: 0,
              name_zh: "系绳匕首",
              name_en: "Paracord Knife",
              finish_known: false,
            },
            replacement: {
              type: "melee",
              def_index: 508,
              paint_index: 568,
              paint_seed: 12,
              name_zh: "M9 刺刀 | 伽玛多普勒",
              name_en: "M9 Bayonet | Gamma Doppler",
              alt_name: "Emerald",
              rarity: "#eb4b4b",
              finish_known: true,
              image_url: "https://cdn.example/m9.webp",
            },
          },
        ],
      },
    });

    render(
      <CosmeticsView
        demoId={9}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 47420920830,
                  type: "melee",
                  def_index: 512,
                  paint_index: 0,
                  paint_seed: undefined,
                  paint_wear: undefined,
                  observed_teams: ["ct"],
                  name_zh: "系绳匕首",
                  name_en: "Paracord Knife",
                  finish_known: false,
                  custom_name: "Ave",
                }),
              ],
            },
          },
        }}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/→\s*★ M9 刺刀/)).toBeTruthy();
    });

    fireEvent.pointerEnter(screen.getByRole("button", { name: /Ave|系绳匕首/ }));
    const tooltip = screen.getByRole("tooltip");
    expect(within(tooltip).getByText(/M9 刺刀/)).toBeTruthy();
    expect(within(tooltip).queryByText(/系绳匕首/)).toBeNull();
  });

  test("disables save when demoId is missing", async () => {
    vi.mocked(saveCustomSkinPlan).mockClear();
    vi.mocked(loadCustomSkinPlan).mockClear();

    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: 10,
                  type: "weapon",
                  model: "ak47",
                  def_index: 7,
                  observed_teams: ["t"],
                  name_zh: "AK原皮",
                }),
              ],
            },
          },
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    fireEvent.click(screen.getByRole("button", { name: /AK原皮/ }));
    fireEvent.click(within(screen.getByTestId("skin-candidate-list")).getAllByRole("button")[0]);
    fireEvent.click(screen.getByRole("button", { name: /确认|Confirm/i }));

    const saveButton = screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i });
    expect(saveButton.disabled).toBe(true);
    expect(screen.getByText(/无法保存.*Demo|Save unavailable.*demo/i)).toBeTruthy();
    expect(saveCustomSkinPlan).not.toHaveBeenCalled();
  });

  test("clears seeded replacements when demoId changes", async () => {
    const workspace = {
      cosmetics: {
        players: {
          [STEAM_ID]: [
            cosmetic({
              item_id: 10,
              type: "weapon",
              model: "ak47",
              def_index: 7,
              observed_teams: ["t"],
              name_zh: "AK原皮",
            }),
          ],
        },
      },
    };
    const seededPlan = {
      ok: true,
      plan: {
        steamid: STEAM_ID,
        items: [
          {
            slot_key: "id:10",
            replacement: {
              catalog_id: 4797,
              def_index: 7,
              paint_index: 340,
              paint_wear: 0.01,
              paint_seed: 12,
              name_zh: "AK-47 | 红线",
              name_en: "AK-47 | Redline",
              image_url: "https://cdn.example/redline.webp",
            },
          },
        ],
      },
    };

    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce(seededPlan);

    const { rerender } = render(
      <CosmeticsView demoId={7} selectedPlayer={{ name: "JW", steamid: STEAM_ID }} workspace={workspace} />,
    );

    await waitFor(() => {
      expect(loadCustomSkinPlan).toHaveBeenCalledWith({ demoId: 7, steamid: STEAM_ID });
    });
    await waitFor(() => {
      expect(screen.getByText(/→\s*.+/)).toBeTruthy();
    });

    vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: null });
    rerender(
      <CosmeticsView demoId={8} selectedPlayer={{ name: "JW", steamid: STEAM_ID }} workspace={workspace} />,
    );

    await waitFor(() => {
      expect(loadCustomSkinPlan).toHaveBeenCalledWith({ demoId: 8, steamid: STEAM_ID });
    });
    await waitFor(() => {
      expect(screen.queryByText(/→\s*.+/)).toBeNull();
    });
  });

  test("keeps hover notice when a glove finish was not retained", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid64: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ type: "glove", finish_known: false, name_zh: "裹手", paint_index: 0, paint_seed: undefined, paint_wear: 0.19942 })] } } }}
      />,
    );

    const card = screen.getAllByRole("button", { name: "裹手" })[0];
    fireEvent.pointerEnter(card);
    expect(screen.getByRole("tooltip").textContent).toContain("No finish is guessed");
    fireEvent.pointerLeave(card);
    fireEvent.contextMenu(card, { clientX: 30, clientY: 40 });
    expect(screen.queryByRole("menu")).toBeNull();
  });

  test("entering customize closes an open detail dialog", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [cosmetic({ name_zh: "CT 刀", observed_teams: ["ct"] })] } } }}
      />,
    );

    fireEvent.click(screen.getAllByRole("button", { name: /★ CT 刀/ })[0]);
    expect(screen.getByRole("dialog")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: /保存自定义皮肤方案|Save custom skin plan/i })).toBeTruthy();
  });

  test("custom mode opens picker for vanilla evidence gun", async () => {
    render(
      <CosmeticsView
        demoId={42}
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({
                  item_id: undefined,
                  type: "weapon",
                  model: "m4a1",
                  def_index: 16,
                  paint_index: 0,
                  paint_seed: 0,
                  paint_wear: 0,
                  observed_teams: ["ct"],
                  name_zh: "M4A4",
                  ownership_evidence: "default_weapon_no_econ_id",
                }),
              ],
            },
          },
        }}
        onlineAssetsEnabled
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /自定义饰品|Customize skins/i }));
    const m4 = screen.getByRole("button", { name: /M4A4/ });
    expect(m4.className).not.toMatch(/opacity-50|grayscale|cursor-not-allowed/);
    fireEvent.click(m4);
    expect(screen.getByPlaceholderText(/搜索皮肤|Search skins/i)).toBeTruthy();
  });

  test("empty inventory still shows default CT/T loadout placeholders", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{ cosmetics: { players: { [STEAM_ID]: [] } } }}
        onlineAssetsEnabled
      />,
    );

    expect(screen.getByTestId("cosmetics-row-ct")).toBeTruthy();
    expect(screen.getByTestId("cosmetics-row-t")).toBeTruthy();
    expect(within(screen.getByTestId("cosmetics-row-ct")).getByText("★ 匕首")).toBeTruthy();
    expect(within(screen.getByTestId("cosmetics-row-ct")).getByText(/手套/)).toBeTruthy();
    expect(within(screen.getByTestId("cosmetics-row-ct")).queryByText(/M4A4|P2000|USP|AK-47/)).toBeNull();

    expect(within(screen.getByTestId("cosmetics-row-t")).getByText(/手套/)).toBeTruthy();
    expect(within(screen.getByTestId("cosmetics-row-t")).queryByText("AK-47")).toBeNull();
    expect(screen.queryByText(/这个 Demo 没有留下可用的饰品记录|This demo contains no usable cosmetic records/)).toBeNull();
  });

  test("demo evidence overrides matching default placeholders", () => {
    render(
      <CosmeticsView
        selectedPlayer={{ name: "JW", steamid: STEAM_ID }}
        workspace={{
          cosmetics: {
            players: {
              [STEAM_ID]: [
                cosmetic({ item_id: 1, observed_teams: ["ct"], name_zh: "CT 刀" }),
              ],
            },
          },
        }}
      />,
    );

    expect(within(screen.getByTestId("cosmetics-row-ct")).getByText(/★ CT 刀/)).toBeTruthy();
    expect(screen.getByTestId("cosmetics-row-t")).toBeTruthy();
  });
});


test("loadout-only customization saves, reloads and restores without weapon edits", async () => {
  const chosen = loadoutCandidates("agent_t")[0];
  const loadout = { agent_t: chosen.def, music_kit: 3 };
  vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: { player_loadout: { music_kit: 3 }, items: [] } });
  vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: { player_loadout: loadout, items: [] }, succeeded: [], failed: [] });
  const props = { demoId: 42, selectedPlayer: { name: "JW", steamid: STEAM_ID }, workspace: { cosmetics: { players: {} } } };
  const view = render(<CosmeticsView {...props} />);
  const music = loadoutCandidates("music_kit").find(row => row.index === 3);
  await waitFor(() => expect(screen.getAllByRole("button", { name: new RegExp(music.nameZh.split("|").at(-1).trim()) })).toHaveLength(2));
  fireEvent.click(screen.getByTestId("cosmetics-customize"));
  fireEvent.click(screen.getByRole("button", { name: "T 探员" }));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: chosen.nameZh }));
  fireEvent.click(screen.getByTestId("cosmetics-save-plan"));
  await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenLastCalledWith(expect.objectContaining({ playerLoadout: loadout, replacements: {} })));
  await waitFor(() => expect(screen.getByTestId("cosmetics-customize")).toBeTruthy());
  view.unmount();
  vi.mocked(loadCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: { player_loadout: loadout, items: [] } });
  vi.mocked(saveCustomSkinPlan).mockResolvedValueOnce({ ok: true, plan: { player_loadout: { music_kit: 3 }, items: [] }, succeeded: [], failed: [] });
  render(<CosmeticsView {...props} />);
  await waitFor(() => expect(within(screen.getByTestId("cosmetics-row-t")).getByRole("button", { name: new RegExp(chosen.nameZh.split("|").at(-1).trim()) })).toBeTruthy());
  fireEvent.click(screen.getByTestId("cosmetics-customize"));
  fireEvent.click(screen.getByTestId("cosmetics-row-t").querySelector('[data-loadout-slot="agent_t"]'));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "沿用 Demo 原设置" }));
  fireEvent.click(screen.getByTestId("cosmetics-save-plan"));
  await waitFor(() => expect(saveCustomSkinPlan).toHaveBeenLastCalledWith(expect.objectContaining({ playerLoadout: { music_kit: 3 }, replacements: {} })));
  await waitFor(() => expect(screen.getByTestId("cosmetics-customize")).toBeTruthy());
});
