const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(path.join(__dirname, 'voice_hud_injection.js'), 'utf8');

// Run the product functions, replacing only Panorama and the encoded fixture.
function functionSource(name) {
    const start = source.indexOf('    function ' + name + '(');
    assert.ok(start >= 0, name);
    const end = source.indexOf('\n    }', start) + 6;
    assert.ok(end > start, name);
    return source.slice(start, end);
}
test("carried C4 inherits the carrier heading on current and older template layouts", () => {
    function panel(_, parent, id) {
        return {
            id, parent, style: {}, AddClass() {}, SetImage() {}, SetScaling() {},
            IsValid() { return true; }, GetParent() { return this.parent; },
            SetParent(value) { this.parent = value; },
        };
    }
    const ctx = vm.createContext({$: {CreatePanel: panel}});
    vm.runInContext(functionSource("ensureRadarMarker"), ctx);
    const player = {}, root = panel("Panel", null, "root");
    ctx.ensureRadarMarker(player, root, 0);
    assert.equal(player.c4Icon.GetParent(), player.rotated);
    assert.equal(player.c4Icon.style.horizontalAlign, "center");
    assert.equal(player.c4Icon.style.verticalAlign, "center");
    // An already-created marker from a verified older template has the upright parent.
    player.c4Icon.SetParent(player.marker);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "radar_carrier.js"), "utf8"), ctx);
    assert.equal(ctx.ensureRadarMarker(player, root, 0), player.marker);
    assert.equal(player.c4Icon.GetParent(), player.rotated);
    assert.equal(player.c4Icon.style.marginLeft, "0px");
});
