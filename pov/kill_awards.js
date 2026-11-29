// Function declarations also serve older verified templates when composed into their shared HUD scope.
function installedKillAwardRules() {
    return /*__CS2_INSIGHT_WEAPON_RULES__*/{"defaultAward":null,"weapons":{}};
}

function decodeKillFeedbackTrack(raw) {
    if (!raw || !raw.length || raw.length < 2) {
        return null;
    }
    const xuids = (raw[0] || []).map(function (xuid) { return String(xuid || ""); });
    const tickRate = Math.max(1, Number(raw[2] || 64000) / 1000);
    const rules = installedKillAwardRules();
    const weapons = raw[3] || [];
    // A spectator's local server settings need not match the recorded server.
    // Without a recorded override, use the installed weapon's base award.
    const economy = {factor: 1, enabled: 1};
    const changes = raw[4] || [];
    let changeIndex = 0;
    let previousTick = 0;
    const events = String(raw[1] || "").split(",").filter(Boolean).map(function (token) {
        const fields = token.split(".");
        previousTick += parseInt(fields[0], 36) || 0;
        const flags = parseInt(fields[2], 36) || 0;
        while (changeIndex < changes.length && changes[changeIndex][0] <= previousTick) {
            const change = changes[changeIndex++];
            economy[change[1]] = change[2];
        }
        let weapon = weapons[parseInt(fields[4], 36) - 1];
        // Fire damage can be reported as the inferno entity for either grenade.
        if (weapon === "inferno" && rules.weapons.molotov === rules.weapons.incgrenade) {
            weapon = "molotov";
        }
        const base = weapon && Object.prototype.hasOwnProperty.call(rules.weapons, weapon)
            ? rules.weapons[weapon] : 0;
        return {
            tick: previousTick,
            attackerXuid: xuids[parseInt(fields[1], 36) || 0] || "",
            headshot: (flags & 1) !== 0,
            armor: (flags & 2) !== 0,
            reward: economy.enabled ? Math.floor(base * economy.factor) : 0,
            weapon: base > 0 && base !== rules.defaultAward ? weapon : "",
            type: "cash",
            tickRate: tickRate,
        };
    }).filter(function (event) {
        return event.attackerXuid && event.tick >= 0;
    });
    return events.length ? { events: events, tickRate: tickRate } : null;
}

function cashAwardEventHtml(event) {
    let message = "";
    let weaponName = "";
    if (event.weapon) {
        if (event.weaponName === undefined) {
            const definition = InventoryAPI.GetItemDefinitionIndexFromDefinitionName("weapon_" + event.weapon);
            const item = InventoryAPI.GetFauxItemIDFromDefAndPaintIndex(definition, 0);
            event.weaponName = String(InventoryAPI.GetItemName(item) || "");
        }
        weaponName = event.weaponName;
    }
    const token = weaponName ? "#Player_Cash_Award_Killed_Enemy" : "#Player_Cash_Award_Killed_Enemy_Generic";
    try { message = String($.Localize(token) || ""); } catch (errLocalize) {}
    if (!message || message === token) {
        message = weaponName
            ? " Award for neutralizing an enemy with the %s2: \x06+$%s1\x01"
            : " Award for neutralizing an enemy: \x06+$%s1\x01";
    }
    message = message.replace(/%s1/g, String(Math.max(0, Number(event.reward) || 0))).replace(/%s2/g, function () { return weaponName; });

    let color = "#edf3f6";
    let segment = "";
    const spans = [];
    function flushSegment() {
        if (segment) {
            spans.push(radioHtmlSpan(color, segment));
            segment = "";
        }
    }
    for (let index = 0; index < message.length; index += 1) {
        const code = message.charCodeAt(index);
        if (code > 0 && code < 0x20) {
            flushSegment();
            color = code === 0x06 ? "#8df05d" : "#edf3f6";
        } else {
            segment += message.charAt(index);
        }
    }
    flushSegment();
    return spans.join("");
}
