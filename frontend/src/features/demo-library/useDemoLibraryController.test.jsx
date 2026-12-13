import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import API from "../../api/api";
import { useDemoLibraryController } from "./useDemoLibraryController";

vi.mock("../../api/api", () => ({
  default: { get: vi.fn() },
  getDemosStreamUrl: () => "/api/demos/stream",
}));

afterEach(() => vi.resetAllMocks());

it("sorts through the API, resets to page one and preserves sorting when paging or refreshing", async () => {
  API.get.mockResolvedValue({ data: { items: [], total: 60 } });
  const { result } = renderHook(() => useDemoLibraryController({ startupInitDone: true, analysis: {} }));
  await act(async () => result.current.setLibraryPage(3));
  API.get.mockClear();
  await act(async () => result.current.setLibrarySort("filename", "asc"));
  expect(result.current.libraryPage).toBe(1);
  expect(API.get.mock.calls.map(([, { params }]) => params)).toEqual([
    { limit: 12, offset: 0, sort_key: "filename", sort_dir: "asc" },
  ]);
  await act(async () => result.current.setLibraryPage(2));
  expect(API.get.mock.lastCall[1].params).toEqual({ limit: 12, offset: 12, sort_key: "filename", sort_dir: "asc" });
  // Free's existing refresh contract takes page first, options second.
  await act(async () => result.current.refreshDemoLibrary(undefined, { manageLoading: false }));
  expect(API.get.mock.lastCall[1].params.offset).toBe(12);
  await act(async () => result.current.setLibrarySort("filename", "desc"));
  expect(API.get.mock.lastCall[1].params).toEqual({ limit: 12, offset: 0, sort_key: "filename", sort_dir: "desc" });
  await act(async () => result.current.setLibraryAdvFilters((filters) => ({ ...filters, mapName: "mirage" })));
  expect(API.get.mock.lastCall[1].params).toMatchObject({ map_name: "mirage", sort_key: "filename", sort_dir: "desc" });
});

it("does not replace newly sorted rows with a slower response for the previous order", async () => {
  const pending = [];
  API.get.mockImplementation(() => new Promise((resolve) => pending.push(resolve)));
  const { result } = renderHook(() => useDemoLibraryController({ startupInitDone: true, analysis: {} }));
  act(() => result.current.setLibrarySort("size", "asc"));
  await act(async () => pending[1]({ data: { items: [{ id: 2 }], total: 1 } }));
  await act(async () => pending[0]({ data: { items: [{ id: 1 }], total: 99 } }));
  expect(result.current.demoLibraryItems).toEqual([{ id: 2 }]);
  expect(result.current.libraryTotal).toBe(1);
  expect(result.current.libraryHasNextPage).toBe(false);
});
