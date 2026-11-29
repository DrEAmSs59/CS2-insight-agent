// Older app HUDs create the carried C4 under the stationary marker. Give it
// the same centered, rotating parent as the carrier's facing indicator.
if (typeof ensureRadarMarker === "function") {
    const makeCarrierMarker = ensureRadarMarker;
    ensureRadarMarker = function (player, parent, index) {
        const marker = makeCarrierMarker(player, parent, index);
        const icon = player.c4Icon;
        if (icon && player.rotated && icon.GetParent() !== player.rotated) {
            icon.SetParent(player.rotated);
            icon.style.marginLeft = "0px";
            icon.style.marginTop = "0px";
            icon.style.horizontalAlign = "center";
            icon.style.verticalAlign = "center";
        }
        return marker;
    };
}
