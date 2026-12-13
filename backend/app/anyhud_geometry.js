function anyHudGeometry() {
    const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
    function box(p, width, height, w, h, space) {
        const scale = Math.min(p.scale, width / w, height / h);
        w *= scale;
        h *= scale;
        return {x:clamp(p.x * (space === "viewport" ? width : width-w),0,width-w), y:clamp(p.y * (space === "viewport" ? height : height-h),0,height-h), w:w, h:h, scale:scale};
    }
    function move(x, y, bounds, width, height, scale, snap) {
        const threshold = snap ? 12 * height / 1080 : 0;
        function axis(pixel, travel) {
            if (travel <= 0 || pixel <= threshold) return 0;
            if (pixel >= travel - threshold) return 1;
            return clamp(pixel / travel, 0, 1);
        }
        return {x:axis(x, width-bounds.w), y:axis(y, height-bounds.h), scale:scale};
    }
    function overlap(a,b) {
        return a.x < b.x+b.w-1 && b.x < a.x+a.w-1 && a.y < b.y+b.h-1 && b.y < a.y+a.h-1;
    }
    function bottomDecoration(key,p,width,height,space) {
        // Native card canvas, two line siblings and emblem: one transform, with
        // their original offsets retained (1920x1080 reference capture).
        const parts={"hud-HA__kills":[141,0,150,300],
            "jsHudHealthArmorAmmoMore.Panel.Panel.Panel":[0,152,184,1],
            "jsHudHealthArmorAmmoMore.Panel.Panel:3.Panel":[248,152,184,1],
            "emblem":[184,120,64,64]};
        const part=parts[key];if(!part)return null;
        const unit=height/1080, group=box(p,width,height,432*unit,204*unit,space);
        const scale=unit*group.scale;
        return {x:group.x+part[0]*scale,y:group.y+part[1]*scale,w:part[2]*scale,h:part[3]*scale};
    }
    return {box:box,move:move,overlap:overlap,clamp:clamp,bottomDecoration:bottomDecoration};
}
