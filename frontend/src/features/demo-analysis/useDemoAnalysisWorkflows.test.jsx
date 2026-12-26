/** @vitest-environment jsdom */
import { useState } from "react";
import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import API from "../../api/api";
import { desktopBridge } from "../../desktop/desktopBridge";
vi.mock("../../desktop/desktopBridge", () => ({ desktopBridge: { resolveDroppedFilePaths: vi.fn() } }));
import { useDemoAnalysisWorkflows } from "./useDemoAnalysisWorkflows";
import { DEMO_ANALYSIS_WORKSPACE_ALGORITHM_VERSION as version } from "./state/analysisCache";
vi.mock("../../api/api", () => ({ default: { post: vi.fn(), get: vi.fn() } }));
const t = (key) => key;
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve=a; reject=b; }); return { promise, resolve, reject }; };
const player = (id) => ({ clips: [{ clip_id: id, start_tick: 10, end_tick: 20 }], match_meta: {} });
function useHarness() {
  const [demos, setDemos] = useState([{ filename: "match.dem", path: "A/match.dem" }]);
  const [parsed, setParsed] = useState([{ players: { same: player("A") } }]);
  const [rounds, setRounds] = useState({});
  const [progress, setProgress] = useState("");
  const flow = useDemoAnalysisWorkflows({
    t, uploadedDemos: demos, setUploadedDemos: setDemos, parsedMatches: parsed, setParsedMatches: setParsed,
    currentMatchIndex: 0, selectedPlayers: { 0: ["same"] }, aiMode: true,
    freezeToDeathRoundsByMatch: rounds, setFreezeToDeathRoundsByMatch: setRounds,
    libraryDemoIdsByIndex: {}, setProgressText: setProgress, setSelectedClientClipUids: vi.fn(),
    autoParseLoadedDemosRef: { current: null }, setBatchLoadError: vi.fn(),
  });
  return { ...flow, parsed, progress, switchDemo: () => {
    setDemos([{ filename: "match.dem", path: "B/match.dem" }]);
    setParsed([{ players: { same: player("B") } }]);
  }};
}
beforeEach(() => vi.clearAllMocks());
it("fetches only visited details, revalidates them and reparses a cleared cache", async () => {
  const demos = [1, 2].map(id => ({
    id, filename: id + ".dem", path: id + ".dem", players: [{ name: "same" }],
    analysis_index: { algorithm_version: version, players: ["same"] },
  }));
  const workspace = { version: 1, algorithm_version: version, rounds: [{}] };
  const first = deferred();
  API.get.mockReturnValueOnce(first.promise).mockResolvedValueOnce({ data: { result: null } });
  API.post.mockResolvedValueOnce({ data: { players: { same: player("reparsed") }, analysis_workspace: workspace } });
  const { result, rerender } = renderHook((index) => {
    const [parsed, setParsed] = useState([null, null]);
    useDemoAnalysisWorkflows({
      t, uploadedDemos: demos, parsedMatches: parsed, setParsedMatches: setParsed,
      currentMatchIndex: index, selectedPlayers: {}, libraryDemoIdsByIndex: {},
      freezeToDeathRoundsByMatch: {}, setFreezeToDeathRoundsByMatch: vi.fn(),
      setProgressText: vi.fn(), setSelectedClientClipUids: vi.fn(), autoParseLoadedDemosRef: { current: null },
    });
    return parsed;
  }, { initialProps: 0 });
  expect(API.get).toHaveBeenCalledTimes(1);
  expect(API.get).toHaveBeenCalledWith("/demos/1");
  rerender(1);
  rerender(0);
  expect(API.get).toHaveBeenCalledTimes(2);
  await act(async () => first.resolve({ data: { result: {
    players: { same: player("cached") }, analysis_workspace: workspace,
  } } }));
  expect(result.current[0].players.same.clips[0].clip_id).toBe("cached");
  expect(API.get).toHaveBeenCalledWith("/demos/2");
  await act(async () => rerender(1));
  expect(API.get).toHaveBeenCalledWith("/demos/2");
  expect(API.post).toHaveBeenCalledTimes(1);
  expect(result.current[1].players.same.clips[0].clip_id).toBe("reparsed");
  rerender(0);
  expect(API.get).toHaveBeenCalledTimes(2);
});
it("uses the incoming library filter when refreshing stale results, without inheriting the previous selection", async () => {
  const demos = [1, 2].map(id => ({
    id, filename: id + ".dem", players: [{ name: "same" }],
    analysis_index: id === 1 ? { freeze_to_death_round_filter: [6, 2] } : null,
  }));
  const auto = { current: null };
  API.post.mockResolvedValue({ data: { players: { same: player("new") } } });
  renderHook(() => useDemoAnalysisWorkflows({
    t, uploadedDemos: demos, parsedMatches: [], setParsedMatches: vi.fn(),
    currentMatchIndex: 0, selectedPlayers: {}, libraryDemoIdsByIndex: {},
    freezeToDeathRoundsByMatch: { 0: { picked: [1] }, 1: { picked: [9] } },
    setFreezeToDeathRoundsByMatch: vi.fn(), setProgressText: vi.fn(),
    setSelectedClientClipUids: vi.fn(), autoParseLoadedDemosRef: auto,
  }));
  await act(async () => { await auto.current(demos); });
  expect(API.post.mock.calls.map(([, body]) => body.freeze_to_death_rounds)).toEqual([[2, 6], null]);
});
it("ignores old parse results and cleanup after switching to another same-named demo", async () => {
  const a = deferred(), b = deferred(); API.post.mockReturnValueOnce(a.promise).mockReturnValueOnce(b.promise);
  const { result } = renderHook(useHarness);
  let old, current;
  act(() => { old = result.current.handleParse(); });
  act(() => result.current.switchDemo());
  act(() => { current = result.current.handleParse(); });
  await act(async () => { a.resolve({ data: { players: { same: player("old-A") } } }); await old; });
  expect(result.current.parsed[0].players.same.clips[0].clip_id).toBe("B");
  expect(result.current.parsingByIndex[0]).toBe(true);
  await act(async () => { b.resolve({ data: { players: { same: player("new-B") } } }); await current; });
  expect(result.current.parsed[0].players.same.clips[0].clip_id).toBe("new-B");
  expect(result.current.parsingByIndex[0]).toBeUndefined();
});
it("does not overwrite a new player's AI review with the old same-name response", async () => {
  const a = deferred(), b = deferred(); API.post.mockReturnValueOnce(a.promise).mockReturnValueOnce(b.promise);
  const { result } = renderHook(useHarness); let old, current;
  act(() => { old = result.current.ensurePlayerAiReview("same"); });
  act(() => result.current.switchDemo());
  act(() => { current = result.current.ensurePlayerAiReview("same"); });
  await act(async () => { b.resolve({ data: { clips: [{ clip_id: "review-B", ai_score: 9 }] } }); await current; });
  await act(async () => { a.resolve({ data: { clips: [{ clip_id: "review-A", ai_score: 1 }] } }); await old; });
  expect(result.current.parsed[0].players.same.clips[0].clip_id).toBe("review-B");
  expect(result.current.parsed[0].players.same.ai_reviewed).toBe(true);
});
it("ignores errors from requests invalidated by reset", async () => {
  const a = deferred(); API.post.mockReturnValue(a.promise);
  const { result } = renderHook(useHarness); let pending;
  act(() => { pending = result.current.handleParse(); });
  act(() => result.current.resetAnalysisWorkflow());
  await act(async () => { a.reject(new Error("late failure")); await pending; });
  expect(result.current.analysisInlineProgress).toBeNull();
  expect(result.current.progress).toBe("");
  expect(result.current.parsingByIndex).toEqual({});
});

it.each(["local", "incomplete", "unavailable", "reordered"])(
  "finishes fast dropped Demo batches and opens a usable match after a failure (%s)",
  async (mode) => {
    const uploads = [1, 2, 3].map(id => ({
      id, filename: id + ".dem", path: id + ".dem", players: [{ name: "same" }],
    }));
    const files = uploads.map(d => new File(["demo"], d.filename));
    const paths = uploads.map(d => "D:\\demos\\" + d.filename);
    const resolve = desktopBridge.resolveDroppedFilePaths;
    if (mode === "unavailable") resolve.mockRejectedValueOnce(new Error("unsupported"));
    else resolve.mockResolvedValueOnce(mode === "local" ? paths
      : mode === "incomplete" ? paths.slice(1) : [...paths].reverse());
    API.post.mockImplementation(async (url) => {
      if (url.endsWith("/1/analyze")) throw new Error("failed");
      if (url.endsWith("/analyze")) return { data: { players: { same: player(url) } } };
      return { data: { uploads } };
    });
    const warn = vi.fn();
    const { result } = renderHook(() => {
      const [demos, setUploadedDemos] = useState(null);
      const [parsed, setParsedMatches] = useState(null);
      const [currentMatchIndex, setCurrentMatchIndex] = useState(0);
      const flow = useDemoAnalysisWorkflows({
        t, uploadedDemos: demos, setUploadedDemos, parsedMatches: parsed, setParsedMatches,
        currentMatchIndex, setCurrentMatchIndex, selectedPlayers: {}, setSelectedPlayers: vi.fn(),
        setActivePlayerTabs: vi.fn(), navigate: vi.fn(), setLibraryDemoIdsByIndex: vi.fn(),
        freezeToDeathRoundsByMatch: {}, setFreezeToDeathRoundsByMatch: vi.fn(),
        libraryDemoIdsByIndex: {}, setProgressText: vi.fn(), setSelectedClientClipUids: vi.fn(),
        autoParseLoadedDemosRef: { current: null }, setBatchLoadError: warn,
      });
      return { ...flow, currentMatchIndex, parsed };
    });
    await act(async () => { await result.current.handleUpload(files); });
    expect(resolve).toHaveBeenCalledWith(files);
    if (mode === "local") expect(API.post).toHaveBeenCalledWith("/demo/open-local", { paths });
    else {
      const [url, form] = API.post.mock.calls[0];
      expect(url).toBe("/demo/upload-multiple");
      expect(form.getAll("files")).toEqual(files);
    }
    expect(result.current.parsing).toBe(false);
    expect(Object.values(result.current.parsingByIndex)).not.toContain(true);
    expect(result.current.currentMatchIndex).toBe(1);
    expect(result.current.parsed.map(Boolean)).toEqual([false, true, true]);
    expect(warn.mock.calls[0][0].failed.map(d => d.filename)).toEqual(["1.dem"]);
  },
);
