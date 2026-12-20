export interface ParsedSvgMap {
  transform: string;
  fill: string | null;
  innerHtml: string;
}

const TARGET_MAP_SIZE = 1024;
const parsedCache = new Map<string, ParsedSvgMap>();
const inflightCache = new Map<string, Promise<ParsedSvgMap | null>>();

export function isSvgMapUrl(url: string | null | undefined): url is string {
  return Boolean(url && /\.svg($|\?)/i.test(url));
}

export function getCachedSvgMap(url: string): ParsedSvgMap | null {
  return parsedCache.get(url) ?? null;
}

function buildViewBoxTransform(svgEl: SVGSVGElement): string {
  const rawVb = svgEl.getAttribute('viewBox');
  let vbX = 0;
  let vbY = 0;
  let vbW = TARGET_MAP_SIZE;
  let vbH = TARGET_MAP_SIZE;

  if (rawVb) {
    const parts = rawVb
      .trim()
      .split(/[\s,]+/)
      .map(Number);
    if (parts.length === 4 && parts.every(Number.isFinite) && parts[2] > 0 && parts[3] > 0) {
      [vbX, vbY, vbW, vbH] = parts;
    }
  } else {
    const w = parseFloat(svgEl.getAttribute('width') ?? '');
    const h = parseFloat(svgEl.getAttribute('height') ?? '');
    if (Number.isFinite(w) && w > 0) vbW = w;
    if (Number.isFinite(h) && h > 0) vbH = h;
  }

  if (vbX === 0 && vbY === 0 && vbW === TARGET_MAP_SIZE && vbH === TARGET_MAP_SIZE) {
    return '';
  }

  const sx = TARGET_MAP_SIZE / vbW;
  const sy = TARGET_MAP_SIZE / vbH;
  return `translate(${-vbX * sx} ${-vbY * sy}) scale(${sx} ${sy})`;
}

const URL_REF_ATTRS = [
  'clip-path',
  'fill',
  'stroke',
  'filter',
  'mask',
  'marker-start',
  'marker-mid',
  'marker-end',
  'style',
] as const;

export function parseAndSanitizeSvg(svgText: string, mapUrl: string): ParsedSvgMap | null {
  if (typeof window === 'undefined' || typeof DOMParser === 'undefined') {
    return null;
  }

  const doc = new DOMParser().parseFromString(svgText, 'image/svg+xml');
  if (doc.querySelector('parsererror')) {
    return null;
  }

  const root = doc.documentElement;
  if (!root || root.tagName.toLowerCase() !== 'svg') {
    return null;
  }
  const svgEl = root as unknown as SVGSVGElement;

  // Strip unsafe or unwanted elements (native <title> causes full-canvas hover tooltips)
  for (const unwanted of Array.from(svgEl.querySelectorAll('script, foreignObject, title'))) {
    unwanted.remove();
  }

  const safePrefix = `m_${mapUrl.replace(/[^a-zA-Z0-9_-]+/g, '_')}_`;
  const idMap = new Map<string, string>();

  const allElements = Array.from(svgEl.querySelectorAll('*'));
  for (const el of allElements) {
    for (const attr of Array.from(el.attributes)) {
      if (/^on/i.test(attr.name)) {
        el.removeAttribute(attr.name);
      }
    }
    const id = el.getAttribute('id');
    if (id) {
      const scopedId = `${safePrefix}${id}`;
      idMap.set(id, scopedId);
      el.setAttribute('id', scopedId);
    }
  }

  if (idMap.size > 0) {
    for (const el of allElements) {
      for (const attrName of URL_REF_ATTRS) {
        const val = el.getAttribute(attrName);
        if (val && val.includes('url(#')) {
          const updated = val.replace(/url\(#([^)]+)\)/g, (match, refId: string) => {
            const scoped = idMap.get(refId);
            return scoped ? `url(#${scoped})` : match;
          });
          if (updated !== val) {
            el.setAttribute(attrName, updated);
          }
        }
      }
      for (const hrefAttr of ['href', 'xlink:href'] as const) {
        const hrefVal = el.getAttribute(hrefAttr);
        if (hrefVal && hrefVal.startsWith('#')) {
          const scoped = idMap.get(hrefVal.slice(1));
          if (scoped) {
            el.setAttribute(hrefAttr, `#${scoped}`);
          }
        }
      }
    }
  }

  const serializer = new XMLSerializer();
  const innerHtml = Array.from(svgEl.childNodes)
    .map((node) => {
      if (node.nodeType === Node.ELEMENT_NODE) {
        return serializer
          .serializeToString(node)
          .replace(/ xmlns="http:\/\/www\.w3\.org\/2000\/svg"/g, '');
      }
      if (node.nodeType === Node.TEXT_NODE) {
        return node.textContent ?? '';
      }
      return '';
    })
    .join('');

  return {
    transform: buildViewBoxTransform(svgEl),
    fill: svgEl.getAttribute('fill'),
    innerHtml,
  };
}

export async function loadSvgMap(url: string): Promise<ParsedSvgMap | null> {
  const cached = parsedCache.get(url);
  if (cached) return cached;

  const inflight = inflightCache.get(url);
  if (inflight) return inflight;

  const promise = fetch(url, { cache: 'force-cache' })
    .then(async (res) => {
      if (!res.ok) return null;
      const text = await res.text();
      const parsed = parseAndSanitizeSvg(text, url);
      if (parsed) {
        parsedCache.set(url, parsed);
      }
      return parsed;
    })
    .catch(() => null)
    .finally(() => {
      inflightCache.delete(url);
    });

  inflightCache.set(url, promise);
  return promise;
}
