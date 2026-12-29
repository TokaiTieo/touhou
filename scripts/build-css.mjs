import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, posix, relative, resolve, sep } from 'node:path';
import { pathToFileURL } from 'node:url';

export const DEFAULT_ENTRY = 'css/vue-game.css';
export const DEFAULT_OUTPUT = 'css/vue-game.bundle.css';

const IMPORT_RE = /^([ \t]*)@import\s+(?:url\(\s*(?:'([^']+)'|"([^"]+)"|([^)'"\s]+))\s*\)|'([^']+)'|"([^"]+)")([^;\n]*);[ \t]*$/gm;
const URL_RE = /url\(\s*(?:'([^']*)'|"([^"]*)"|([^)'"\s]+))\s*\)/gi;

function toPosix(filePath) {
    return filePath.split(sep).join(posix.sep);
}

function normalizeNewlines(text) {
    return text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
}

function isExternalOrAbsoluteUrl(target) {
    const trimmed = target.trim();
    return (
        !trimmed
        || trimmed.startsWith('/')
        || trimmed.startsWith('#')
        || trimmed.startsWith('//')
        || /^[a-z][a-z0-9+.-]*:/i.test(trimmed)
    );
}

export function rewriteRelativeUrls(cssText, fromFile, toFile) {
    const fromDir = dirname(resolve(fromFile));
    const toDir = dirname(resolve(toFile));
    if (fromDir === toDir) return cssText;

    return cssText.replace(URL_RE, (match, sq, dq, bare) => {
        const raw = sq ?? dq ?? bare ?? '';
        const quote = sq !== undefined ? "'" : dq !== undefined ? '"' : '';
        if (isExternalOrAbsoluteUrl(raw)) return match;

        const hashIdx = raw.indexOf('#');
        const queryIdx = raw.indexOf('?');
        const cutIdx = hashIdx === -1 ? queryIdx : queryIdx === -1 ? hashIdx : Math.min(hashIdx, queryIdx);
        const filePart = cutIdx === -1 ? raw : raw.slice(0, cutIdx);
        const suffix = cutIdx === -1 ? '' : raw.slice(cutIdx);
        if (!filePart) return match;

        const absTarget = resolve(fromDir, filePart);
        let rel = toPosix(relative(toDir, absTarget));
        if (!rel.startsWith('.') && !rel.startsWith('/')) rel = `./${rel}`;
        return `url(${quote}${rel}${suffix}${quote})`;
    });
}

function stripLeadingCharset(cssText) {
    return cssText.replace(/^\s*@charset\s+["'][^"']+["']\s*;\s*/i, '');
}

function consumeBalancedParens(text, openIndex) {
    let depth = 0;
    for (let i = openIndex; i < text.length; i += 1) {
        const ch = text[i];
        if (ch === '(') depth += 1;
        else if (ch === ')') {
            depth -= 1;
            if (depth === 0) return i;
        }
    }
    return -1;
}

function parseImportModifiers(rawTail, relLabel, fullRule) {
    let rest = rawTail.trim();
    let layer = null;
    let supports = null;

    if (!rest) return { layer, supports, media: '' };

    const layerMatch = rest.match(/^layer(?:\s*\(\s*([^)]*?)\s*\))?(?=\s|$)/i);
    if (layerMatch) {
        layer = (layerMatch[1] || '').trim();
        if (layerMatch[0].includes('(') && !layer) {
            throw new Error(`Empty @import layer() clause in ${relLabel}: ${fullRule.trim()}`);
        }
        rest = rest.slice(layerMatch[0].length).trim();
    }

    const supportsMatch = rest.match(/^supports\s*\(/i);
    if (supportsMatch) {
        const openIdx = supportsMatch[0].length - 1;
        const closeIdx = consumeBalancedParens(rest, openIdx);
        if (closeIdx === -1) {
            throw new Error(`Malformed @import supports(...) clause in ${relLabel}: ${fullRule.trim()}`);
        }
        supports = rest.slice(openIdx + 1, closeIdx).trim();
        if (!supports) {
            throw new Error(`Empty @import supports() clause in ${relLabel}: ${fullRule.trim()}`);
        }
        rest = rest.slice(closeIdx + 1).trim();
    }

    if (/(?:^|\s)(?:layer(?:\s*\(|\s|$)|supports\s*\()/i.test(rest)) {
        throw new Error(`Unsupported or out-of-order @import modifier in ${relLabel}: ${fullRule.trim()}`);
    }

    return { layer, supports, media: rest };
}

function wrapInlinedImport(inlined, importedLabel, indent, rawTail, relLabel, fullRule) {
    const trimmedTail = rawTail.trim();
    const { layer, supports, media } = parseImportModifiers(rawTail, relLabel, fullRule);

    let wrapped = inlined;
    if (media) {
        wrapped = `${indent}@media ${media} {\n${wrapped}\n${indent}}`;
    }
    if (supports !== null) {
        const condition = /^(?:not\s*\(|\(|[a-z][a-z0-9-]*\s*\()/i.test(supports)
            ? supports
            : `(${supports})`;
        wrapped = `${indent}@supports ${condition} {\n${wrapped}\n${indent}}`;
    }
    if (layer !== null) {
        const head = layer ? `@layer ${layer}` : '@layer';
        wrapped = `${indent}${head} {\n${wrapped}\n${indent}}`;
    }

    const label = trimmedTail ? `${importedLabel} (${trimmedTail})` : importedLabel;
    return `${indent}/* >>> ${label} */\n${wrapped}\n`;
}

export function bundleCss(entryPath = DEFAULT_ENTRY, outputPath = DEFAULT_OUTPUT, rootDir = process.cwd()) {
    const absRoot = resolve(rootDir);
    const absEntry = resolve(absRoot, entryPath);
    const absOutput = resolve(absRoot, outputPath);
    const sources = [];

    function inlineFile(absFile, stack) {
        if (!existsSync(absFile)) {
            throw new Error(`Missing CSS source file: ${toPosix(relative(absRoot, absFile))}`);
        }
        if (stack.includes(absFile)) {
            const cycle = [...stack, absFile].map(p => toPosix(relative(absRoot, p))).join(' -> ');
            throw new Error(`Circular CSS @import detected: ${cycle}`);
        }

        const relLabel = toPosix(relative(absRoot, absFile));
        sources.push(relLabel);
        const nextStack = [...stack, absFile];

        const raw = stripLeadingCharset(normalizeNewlines(readFileSync(absFile, 'utf8')));

        // Split block comments first: resolve @import on raw non-comment chunks against
        // dirname(absFile), and rewrite relative url(...) only on non-comment, non-@import CSS.
        const chunks = raw.split(/(\/\*[\s\S]*?\*\/)/g);
        const processed = chunks.map((chunk, index) => {
            if (index % 2 === 1) return chunk;
            let out = '';
            let lastIndex = 0;
            for (const match of chunk.matchAll(IMPORT_RE)) {
                out += rewriteRelativeUrls(chunk.slice(lastIndex, match.index), absFile, absOutput);
                lastIndex = match.index + match[0].length;
                const [full, indent, uSq, uDq, uBare, sSq, sDq, mediaTail] = match;
                const target = (uSq ?? uDq ?? uBare ?? sSq ?? sDq ?? '').trim();
                if (!target || isExternalOrAbsoluteUrl(target)) {
                    throw new Error(`Unsupported external @import in ${relLabel}: ${full.trim()}`);
                }
                const importedFile = resolve(dirname(absFile), target);
                const importedLabel = toPosix(relative(absRoot, importedFile));
                const inlined = inlineFile(importedFile, nextStack).trimEnd();
                out += wrapInlinedImport(inlined, importedLabel, indent, mediaTail, relLabel, full);
            }
            out += rewriteRelativeUrls(chunk.slice(lastIndex), absFile, absOutput);
            return out;
        }).join('');

        return processed;
    }

    const body = inlineFile(absEntry, []).replace(/^\n+/, '').replace(/\n*$/, '\n');
    const header = [
        `/* AUTO-GENERATED by scripts/build-css.mjs from ${toPosix(relative(absRoot, absEntry))} — DO NOT EDIT DIRECTLY.`,
        ' * Run `npm run build:css` after editing css/vue-game.css or css/components/*.css.',
        ' */',
        '',
    ].join('\n');

    return {
        content: `${header}${body}`,
        sources,
        entry: toPosix(relative(absRoot, absEntry)),
        output: toPosix(relative(absRoot, absOutput)),
    };
}

export function runCli(argv = process.argv.slice(2), rootDir = process.cwd()) {
    let check = false;
    let entry = DEFAULT_ENTRY;
    let out = DEFAULT_OUTPUT;

    for (let i = 0; i < argv.length; i += 1) {
        const arg = argv[i];
        if (arg === '--check') check = true;
        else if (arg === '--entry' && argv[i + 1]) { entry = argv[++i]; }
        else if (arg === '--out' && argv[i + 1]) { out = argv[++i]; }
        else {
            throw new Error(`Unknown argument: ${arg}`);
        }
    }

    const result = bundleCss(entry, out, rootDir);
    const absOutput = resolve(rootDir, out);

    if (check) {
        if (!existsSync(absOutput)) {
            console.error(`CSS bundle missing: ${result.output}. Run "npm run build:css" to generate it.`);
            return 1;
        }
        const existing = normalizeNewlines(readFileSync(absOutput, 'utf8'));
        if (existing !== result.content) {
            console.error(
                `CSS bundle out of sync: ${result.output} does not match ${result.entry} and its @imports. `
                + 'Run "npm run build:css" to regenerate it.'
            );
            return 1;
        }
        console.log(
            `CSS bundle up to date: ${result.output} (${result.sources.length} files merged, ${Buffer.byteLength(result.content, 'utf8')} bytes)`
        );
        return 0;
    }

    mkdirSync(dirname(absOutput), { recursive: true });
    writeFileSync(absOutput, result.content, 'utf8');
    console.log(
        `Built ${result.output} (${result.sources.length} files merged, ${Buffer.byteLength(result.content, 'utf8')} bytes)`
    );
    return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
    process.exitCode = runCli();
}
