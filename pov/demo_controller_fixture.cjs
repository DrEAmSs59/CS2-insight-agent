const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
// Stock DemoUI stays in the player's installation. With a local game, exercise
// the real assembled prefix in memory. Always validate the distributable recipe.
const csgo = process.env.CS2_INSIGHT_TEST_CSGO;
const {execFileSync} = require('node:child_process');
function controllerSource(filename) {
    const vpk = csgo ? execFileSync(process.env.PYTHON || 'python', ['-B', '-c', [
        'import sys',
        'from pathlib import Path',
        'sys.path.insert(0, "backend")',
        'from app.pov_local import PROFILES, local_template',
        'name = sys.argv[1]',
        'sys.stdout.buffer.write(local_template((Path("pov") / name).read_bytes(), PROFILES[name], Path(sys.argv[2])))',
    ].join(';'), filename, csgo], {cwd: path.join(__dirname, '..'), windowsHide: true})
        : fs.readFileSync(path.join(__dirname, filename));
    assert.equal(vpk.readUInt32LE(0), 0x55aa1234);
    assert.equal(vpk.readUInt32LE(4), 2);
    const dataStart = 28 + vpk.readUInt32LE(8);
    let cursor = 28;
    function string() {
        const end = vpk.indexOf(0, cursor);
        const value = vpk.toString('utf8', cursor, end);
        cursor = end + 1;
        return value;
    }
    for (let ext; (ext = string());) {
        for (let dir; (dir = string());) {
            for (let name; (name = string());) {
                const preload = vpk.readUInt16LE(cursor + 4);
                const archive = vpk.readUInt16LE(cursor + 6);
                const offset = vpk.readUInt32LE(cursor + 8);
                const size = vpk.readUInt32LE(cursor + 12);
                cursor += 18;
                const prefix = vpk.subarray(cursor, cursor + preload);
                cursor += preload;
                if (`${dir}/${name}.${ext}` !== 'panorama/scripts/hud/huddemocontroller.vts_c') continue;
                assert.equal(archive, 0x7fff);
                const resource = Buffer.concat([prefix, vpk.subarray(dataStart + offset, dataStart + offset + size)]);
                for (let i = 0; i < resource.readUInt32LE(12); i++) {
                    const block = 16 + i * 12;
                    if (resource.toString('ascii', block, block + 4) !== 'DATA') continue;
                    const start = block + 4 + resource.readUInt32LE(block + 4);
                    const source = resource.toString('utf8', start, start + resource.readUInt32LE(block + 8));
                    const marker = source.indexOf('/*__CS2_INSIGHT_INJECTION_BEGIN__*/');
                    assert.ok(csgo ? marker > 0 : marker === 0, 'stock prefix only in a local session');
                    return source.slice(0, marker);
                }
            }
        }
    }
    throw new Error(`Missing controller in ${filename}`);
}

module.exports = {controllerSource, csgo};
