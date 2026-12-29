// A flat, printable souvenir. No save payload, player name, clock, hidden metadata
// or chat history is available to this painter.
import { getSceneArtwork } from '../ghost/ui/scene-art.js';

const serif = '"KaiTi", "STKaiti", "SimSun", serif';
const sans = '"Microsoft YaHei UI", "PingFang SC", sans-serif';
const ink = '#2c2923';
const gold = '#f8d08c';
const width = 1600, height = 960;

async function image(src) {
    const img = new Image();
    img.src = src;
    await img.decode();
    return img;
}

const WOODCUT_ID_RE = /^[a-z_]+\.[012]$/;
let printsAtlasPromise = null;

export function resetPrintsAtlasCache() {
    printsAtlasPromise = null;
}

export async function loadPrintsAtlas() {
    if (!printsAtlasPromise) {
        printsAtlasPromise = (async () => {
            const request = await fetch('/static/ui/waymark-prints.svg');
            if (!request.ok) throw new Error('Missing woodcuts');
            const doc = new DOMParser().parseFromString(await request.text(), 'image/svg+xml');
            const defsBlocks = Array.from(doc.querySelectorAll('defs'));
            if (!defsBlocks.length) throw new Error('Invalid woodcut atlas');
            const serializer = new XMLSerializer();
            const sharedParts = [];
            const woodcuts = new Map();
            for (const defs of defsBlocks) {
                for (const child of Array.from(defs.children)) {
                    const id = child.getAttribute('id') || '';
                    const markup = serializer.serializeToString(child);
                    if (WOODCUT_ID_RE.test(id)) {
                        woodcuts.set(id, markup);
                    } else {
                        sharedParts.push(markup);
                    }
                }
            }
            return { sharedDefs: sharedParts.join(''), woodcuts };
        })().catch(error => {
            printsAtlasPromise = null;
            throw error;
        });
    }
    return printsAtlasPromise;
}

export function buildMinimalPrintSvg(atlas, id) {
    if (!WOODCUT_ID_RE.test(id) || !atlas?.woodcuts?.has(id)) {
        throw new Error('Unknown woodcut');
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 160" width="340" height="340"><defs>${atlas.sharedDefs}${atlas.woodcuts.get(id)}</defs><use href="#${id}"/></svg>`;
}

async function prints(ids) {
    const atlas = await loadPrintsAtlas();
    return Promise.all(ids.map(id => {
        const svg = buildMinimalPrintSvg(atlas, id);
        return image('data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg));
    }));
}

// Balance short Chinese text, keeping names and the closing punctuation on their line.
function lines(ctx, value, limit) {
    if (ctx.measureText(value).width <= limit) return [value];
    const chars = [...value];
    const width = [0];
    for (const char of chars) width.push(width.at(-1) + ctx.measureText(char).width);
    const words = new Set();
    if (typeof Intl.Segmenter === 'function') {
        for (const word of new Intl.Segmenter('zh-CN', {granularity:'word'}).segment(value)) words.add(word.index);
    }
    const best = [{ cost:0, rows:[] }];
    for (let end=1; end<=chars.length; end++) {
        let pick = { cost:Infinity };
        for (let start=end-1; start>=0; start--) {
            const used = width[end] - width[start];
            if (used > limit) break;
            if (!best[start].rows || '。！？，、」”》）…'.includes(chars[start]) || '「“《（'.includes(chars[end-1])) continue;
            const cut = end===chars.length || '。！？，、」”》）'.includes(chars[end-1]) ? 0 : words.has(end) ? .026 : .11;
            const cost = best[start].cost + .6 + (1-used/limit) ** 2 + cut;
            if (cost < pick.cost) pick = { cost, rows:[...best[start].rows, chars.slice(start,end).join('')] };
        }
        best.push(pick);
    }
    return best.at(-1).rows || [value];
}

function write(ctx, text, x, y, maxWidth, color, font) {
    ctx.font = font;
    ctx.fillStyle = color;
    ctx.fillText(text, x, y, maxWidth);
}

function rule(ctx, x, y, half, color) {
    ctx.fillStyle = color;
    ctx.fillRect(x - half, y - 1, half - 16, 2);
    ctx.fillRect(x + 16, y - 1, half - 16, 2);
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(Math.PI / 4);
    ctx.fillRect(-6,-6,12,12);
    ctx.restore();
}

function panel(ctx, side, stamp, x, color) {
    ctx.textAlign = 'center';
    ctx.save();
    ctx.shadowBlur = 10;
    ctx.shadowColor = '#25190345';
    ctx.shadowOffsetY = 5;
    ctx.drawImage(stamp, x - 132, 154, 264, 264);
    ctx.restore();
    write(ctx, side.title, x, 488, 620, color, '700 55px ' + serif);
    ctx.font = '600 27px ' + sans;
    const parts = side.cause.split(' · ');
    const cause = parts.length===2 && (side.cause.startsWith('《') || ctx.measureText(side.cause).width>582)
        ? parts : lines(ctx, side.cause, 582);
    cause.forEach((row, i) => write(ctx, row, x, 555 + (i-(cause.length-1)/2)*39, 615, color, '600 27px ' + sans));
    rule(ctx, x, 613, 255, '#b38655');
    let size = 33;
    let body;
    do {
        ctx.font = size + 'px ' + serif;
        body = lines(ctx, side.text, 574);
        if (body.length <= 4) break;
        size -= 1;
    } while (size >= 22);
    const spacing = Math.min(56, 196 / body.length);
    ctx.textAlign = body.length === 1 ? 'center' : 'left';
    const start = body.length === 1 ? x : x - 297;
    body.forEach((row, i) => write(ctx, row, start, 742 + (i-(body.length-1)/2)*spacing, 606, ink, size + 'px ' + serif));
}

export async function souvenir(scene, sheet) {
    if (!sheet.changed) throw new Error('Two different paths are required');
    const [panorama, stamps] = await Promise.all([
        image(getSceneArtwork(scene)), prints([sheet.ours.id, sheet.theirs.id]), document.fonts.ready
    ]);
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    const paper = ctx.createLinearGradient(0,0,width,0);
    ['#f1e1bc','#fff9e9','#f8efd8','#ebd9b7','#fcf2dd','#fff5e4','#f2dfbd'].forEach((tone,i) =>
        paper.addColorStop([0,.085,.467,.5,.534,.88,1][i], tone));
    ctx.fillStyle = paper;
    ctx.fillRect(0,0,width,height);
    const strip = 304;
    const ratio = Math.min(panorama.width / width, panorama.height / strip);
    ctx.drawImage(panorama, (panorama.width - width * ratio) / 2, (panorama.height - strip * ratio) * .44,
        width * ratio, strip * ratio, 0, 0, width, strip);
    const shade = ctx.createLinearGradient(0,0,0,strip);
    shade.addColorStop(0,'#0a2029eb');
    shade.addColorStop(1,'#0b233252');
    ctx.fillStyle = shade;
    ctx.fillRect(0,0,width,strip);
    ctx.fillStyle = gold;
    ctx.fillRect(0,strip-5,width,5);
    ctx.textAlign = 'center';
    ctx.shadowBlur = 8;
    ctx.shadowColor = '#0a1625';
    write(ctx, '风  物  志    ·    双  景  笺', 800, 76, 520, gold, '600 28px ' + serif);
    write(ctx, scene, 800, 176, 492, '#fffae6','700 78px ' + serif);
    write(ctx, sheet.kind, 800, 240, 464, '#fff7d7', '28px ' + sans);
    ctx.shadowBlur = 0;
    rule(ctx, 800, 273, 148, gold);
    ctx.strokeStyle = '#94704b';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.setLineDash([5,9]);
    ctx.moveTo(800, 345);
    ctx.lineTo(800, 856);
    ctx.stroke();
    ctx.setLineDash([]);
    panel(ctx, sheet.ours, stamps[0], 416, '#134946');
    panel(ctx, sheet.theirs, stamps[1], 1184, '#8e2c1e');
    ctx.strokeStyle = '#a5834f';
    ctx.strokeRect(22,22,width-44,height-44);
    ctx.strokeRect(29,29,width-58,height-58);
    rule(ctx, 417, 884, 263, '#ad8859');
    rule(ctx, 1183, 884, 263, '#ad8859');
    ctx.textAlign = 'center';
    write(ctx, '东 方 异 变 录', 800, 893, 203, '#802719', '700 25px ' + serif);
    return new Promise((resolve, reject) => canvas.toBlob(blob =>
        blob ? resolve(blob) : reject(new Error('Could not print the card')), 'image/png'));
}
