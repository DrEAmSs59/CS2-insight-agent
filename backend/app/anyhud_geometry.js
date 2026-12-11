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
    return {box:box,move:move,overlap:overlap,clamp:clamp};
}
