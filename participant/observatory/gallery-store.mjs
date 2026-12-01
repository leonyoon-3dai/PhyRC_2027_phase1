// The owner-private Site authenticates readers before this Worker. Only the publisher can write.
const galleryCatalogKey = 'gallery/catalog.json';
const galleryMediaPrefix = 'gallery/media/';
const galleryId = /^atlas-demo(\d{4,})-a(\d{2,})$/;
const galleryFile = /^(atlas-demo\d{4,}-a\d{2,})-([a-f0-9]{16})\.(gif|jpg)$/;
const galleryHash = /^[a-f0-9]{64}$/;
const galleryCaps = { gif: 96 * 1024 ** 2, jpg: 8 * 1024 ** 2, catalog: 2 * 1024 ** 2 };

function galleryResponse(status, text = null, extraHeaders = {}) {
  return new Response(text, {status, headers: {
    'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff', ...extraHeaders,
  }});
}

function galleryWriteAllowed(request, secret) {
  const origin = request.headers.get('Origin');
  const supplied = request.headers.get('X-Atlas-Gallery-Write-Key');
  if ((origin !== null && origin !== new URL(request.url).origin) ||
      request.headers.get('X-Atlas-Gallery-Publish') !== '1' || !galleryHash.test(secret || '') ||
      !galleryHash.test(supplied || '')) return false;
  let difference = 0;
  for (let i = 0; i < secret.length; i++) difference |= secret.charCodeAt(i) ^ supplied.charCodeAt(i);
  return difference === 0;
}

function galleryObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

// Return indexed attempts so the current manifest can be checked before compare-and-swap.
function indexGallery(catalog) {
  if (!galleryObject(catalog) || catalog.schema !== 1 || !Array.isArray(catalog.demos) || !galleryObject(catalog.assets)) {
    throw Error('Invalid gallery catalog');
  }
  const attempts = new Map();
  const referenced = new Set();
  const numbers = new Set();
  for (const demo of catalog.demos) {
    if (!Number.isSafeInteger(demo?.number) || demo.number < 1 || numbers.has(demo.number) ||
        !Array.isArray(demo.attempts) || !demo.attempts.length) throw Error('Invalid or duplicate demo');
    numbers.add(demo.number);
    for (const attempt of demo.attempts) {
      const match = galleryId.exec(attempt?.id);
      if (!match || Number(match[1]) !== demo.number || Number(match[2]) < 1 || attempts.has(attempt.id)) {
        throw Error('Invalid or duplicate attempt ID');
      }
      if ('terminal_slot' in attempt) {
        const slot = attempt.terminal_slot;
        if (!galleryObject(slot) || typeof slot.saved !== 'boolean' || !Number.isSafeInteger(slot.step) ||
            slot.step < 0 || slot.step !== attempt.last ||
            (slot.saved && (typeof slot.sha256 !== 'string' || !galleryHash.test(slot.sha256))) ||
            Object.keys(slot).some(key => !['saved', 'step', ...(slot.saved ? ['sha256'] : [])].includes(key)))
          throw Error('Invalid public terminal slot');
      }
      if ('end_source_promoted' in attempt && typeof attempt.end_source_promoted !== 'boolean')
        throw Error('Invalid source promotion');
      attempts.set(attempt.id, attempt);
      for (const [field, suffix] of [['gif', 'gif'], ['poster', 'jpg']]) {
        const path = attempt[field];
        if (path == null || path === '') continue;
        const name = typeof path === 'string' && path.startsWith('media/') ? path.slice(6) : '';
        const file = galleryFile.exec(name);
        const asset = Object.hasOwn(catalog.assets, name) && catalog.assets[name];
        if (!file || file[1] !== attempt.id || file[3] !== suffix || !galleryObject(asset) ||
            !galleryHash.test(asset.sha256) || !asset.sha256.startsWith(file[2]) ||
            !Number.isSafeInteger(asset.size) || asset.size < 1 || asset.size > galleryCaps[suffix]) {
          throw Error('Invalid gallery asset reference');
        }
        referenced.add(name);
      }
    }
  }
  if (referenced.size !== Object.keys(catalog.assets).length) throw Error('Unreferenced gallery asset');
  return attempts;
}

function galleryDigest(object) {
  const hash = object.checksums?.sha256;
  if (!hash) return object.customMetadata?.sha256;
  return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
}

async function galleryObjectsPresent(bucket, assets) {
  const missing = new Set(Object.keys(assets));
  let cursor;
  // Page by prefix so publishing dozens of shows needs only a handful of R2 subrequests.
  while (missing.size) {
    const page = await bucket.list({prefix: galleryMediaPrefix, include: ['customMetadata'], limit: 500, cursor});
    for (const object of page.objects) {
      const name = object.key.slice(galleryMediaPrefix.length);
      if (!missing.has(name)) continue;
      if (assets[name].size !== object.size || assets[name].sha256 !== galleryDigest(object)) return false;
      missing.delete(name);
    }
    if (!page.truncated) break;
    cursor = page.cursor;
  }
  return missing.size === 0;
}

async function putGalleryCatalog(request, bucket) {
  const match = request.headers.get('If-Match');
  const none = request.headers.get('If-None-Match');
  if (!((none === '*' && match === null) || (none === null && /^"[^"\s,]+"$/.test(match || '')))) {
    return galleryResponse(428, 'Supply one catalog write precondition');
  }
  const existing = await bucket.get(galleryCatalogKey);
  if (existing ? existing.httpEtag !== match : none !== '*') return galleryResponse(412, 'Catalog changed');
  const contents = await request.text();
  let catalog, attempts;
  try {
    catalog = JSON.parse(contents);
    attempts = indexGallery(catalog);
  } catch (error) {
    return galleryResponse(400, error instanceof SyntaxError ? 'Invalid catalog JSON' : error.message);
  }
  if (existing) {
    const previous = indexGallery(await existing.json());
    const technical = new Set((request.headers.get('X-Atlas-Technical-Launches') || '').split(','));
    for (const [id, old] of previous) {
      const updated = attempts.get(id);
      // The authenticated publisher checks these IDs against the private scheduler ledger.
      const sourceOnly = old.start_mode === 'checkpoint' && old.verified_stage === old.source_gate && old.source_gate !== old.target_gate;
      if (!updated && technical.has(id) && old.first === 0 && old.last === 0 && !old.scoreValid &&
          !old.gif && !old.poster && !old.mp4 && !old.frames && (!old.verified_stage || sourceOnly) && !old.start_only_observation) continue;
      if (!updated || (old.gif && !updated.gif) || (old.poster && !updated.poster)) {
        return galleryResponse(409, 'Catalog would remove an archived attempt or media');
      }
      if ((old.terminal_slot?.saved && (updated.terminal_slot?.sha256 !== old.terminal_slot.sha256 ||
           updated.terminal_slot?.step !== old.terminal_slot.step)) ||
          (old.end_source_promoted && !updated.end_source_promoted))
        return galleryResponse(409, 'Catalog would replace a terminal slot or source promotion');
    }
  }
  if (!await galleryObjectsPresent(bucket, catalog.assets)) return galleryResponse(409, 'Missing or mismatched gallery asset');
  const onlyIf = new Headers(match ? {'If-Match': match} : {'If-None-Match': '*'});
  const result = await bucket.put(galleryCatalogKey, contents, {onlyIf, httpMetadata: {contentType: 'application/json'}});
  return result ? galleryResponse(201, null, {ETag: result.httpEtag}) : galleryResponse(412, 'Catalog changed');
}

async function putGalleryAsset(request, bucket, key, file) {
  if (request.headers.get('If-None-Match') !== '*' || request.headers.has('If-Match')) {
    return galleryResponse(428, 'Immutable assets require If-None-Match: *');
  }
  const sha256 = request.headers.get('X-Atlas-SHA256');
  if (!galleryHash.test(sha256 || '') || !sha256.startsWith(file[2])) return galleryResponse(400, 'Invalid asset checksum');
  const contentType = file[3] === 'gif' ? 'image/gif' : 'image/jpeg';
  const result = await bucket.put(key, request.body, {
    onlyIf: new Headers({'If-None-Match': '*'}), sha256, customMetadata: {sha256}, httpMetadata: {contentType},
  });
  return result ? galleryResponse(201, null, {ETag: result.httpEtag}) : galleryResponse(412, 'Asset already exists');
}

export async function galleryStore(request, env) {
  const key = new URL(request.url).pathname.slice(1);
  const catalog = key === galleryCatalogKey;
  const file = key.startsWith(galleryMediaPrefix) && galleryFile.exec(key.slice(galleryMediaPrefix.length));
  if (!catalog && !file) return galleryResponse(404);
  if (!['GET', 'HEAD', 'PUT'].includes(request.method)) return galleryResponse(405, null, {Allow: 'GET, HEAD, PUT'});
  if (request.method === 'PUT' && !galleryWriteAllowed(request, env.ATLAS_GALLERY_WRITE_KEY)) return galleryResponse(403);
  if (!env.BUCKET) return galleryResponse(503, 'Gallery storage is unavailable');
  try {
    if (request.method === 'PUT') {
      const length = request.headers.get('Content-Length');
      if (!/^[1-9]\d*$/.test(length || '') || !request.body) return galleryResponse(411, 'Content-Length required');
      if (Number(length) > galleryCaps[catalog ? 'catalog' : file[3]]) return galleryResponse(413, 'Gallery object too large');
      return catalog ? await putGalleryCatalog(request, env.BUCKET) : await putGalleryAsset(request, env.BUCKET, key, file);
    }
    const object = request.method === 'HEAD' ? await env.BUCKET.head(key) : await env.BUCKET.get(key);
    if (!object) return galleryResponse(404);
    const headers = {
      ETag: object.httpEtag,
      'Cache-Control': catalog ? 'private, no-cache' : 'private, max-age=86400, immutable',
    };
    const tags = request.headers.get('If-None-Match')?.split(',').map(x => x.trim().replace(/^W\//, '')) || [];
    if (tags.includes('*') || tags.includes(object.httpEtag)) return galleryResponse(304, null, headers);
    headers['Content-Length'] = String(object.size);
    headers['Content-Type'] = catalog ? 'application/json; charset=utf-8' : file[3] === 'gif' ? 'image/gif' : 'image/jpeg';
    if (!catalog) headers['X-Atlas-SHA256'] = galleryDigest(object) || '';
    return galleryResponse(200, request.method === 'HEAD' ? null : object.body, headers);
  } catch (error) {
    if (request.method === 'PUT' && /checksum|digest mismatch/i.test(error.message || '')) {
      return galleryResponse(422, 'Gallery object checksum mismatch');
    }
    return galleryResponse(503, 'Gallery storage operation failed');
  }
}
