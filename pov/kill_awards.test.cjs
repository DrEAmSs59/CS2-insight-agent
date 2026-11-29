const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

test("kill awards use game values, native localized names and recorded economics", () => {
    const source = fs.readFileSync(path.join(__dirname, "kill_awards.js"), "utf8");
    const ctx = vm.createContext({
        radioHtmlSpan: (_, text) => text,
        $: { Localize: token => ({
            "#Player_Cash_Award_Killed_Enemy_Generic": "击杀 +$%s1",
            "#Player_Cash_Award_Killed_Enemy": "使用 %s2 击杀 +$%s1",
        })[token] },
        InventoryAPI: {
            GetItemDefinitionIndexFromDefinitionName: name => {
                assert.equal(name, "weapon_taser");
                return 31;
            },
            GetFauxItemIDFromDefAndPaintIndex: (def, paint) => {
                assert.deepEqual([def, paint], [31, 0]);
                return "base-zeus";
            },
            GetItemName: id => {
                assert.equal(id, "base-zeus");
                return "电击枪";
            },
        },
    });
    vm.runInContext(source, ctx);
    ctx.installedKillAwardRules = () => ({
        defaultAward: 307, weapons: { ak47: 307, cz75a: 307, taser: 104, xm1014: 606 },
    });
    const rows = ["1.0.0.0.1", "1.0.0.0.2", "1.0.0.0.3", "1.0.0.0.4",
        "1.0.0.0.0", "1.0.0.0.2", "1.0.0.0.2", "1.0.0.0.5"];
    const raw = [["123"], rows.join(","), 64000, ["ak47", "taser", "cz75a", "xm1014", "world"],
        [[6, "factor", 0.5], [7, "enabled", 0]]];
    const { events } = ctx.decodeKillFeedbackTrack(raw);
    assert.deepEqual(Array.from(events, e => e.reward), [307, 104, 307, 606, 0, 52, 0, 0]);
    assert.equal(ctx.cashAwardEventHtml(events[0]), "击杀 +$307");
    assert.equal(ctx.cashAwardEventHtml(events[1]), "使用 电击枪 击杀 +$104");
    assert.equal(ctx.cashAwardEventHtml(events[2]), "击杀 +$307");
    assert.equal(ctx.cashAwardEventHtml(events[5]), "使用 电击枪 击杀 +$52");
});
