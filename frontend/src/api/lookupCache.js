const allowed = new Set(['/branches/', '/branches/departments/', '/branches/designations/', '/shifts/']);

export function createLookupCache(load, getScope, now = Date.now) {
  const entries = new Map();
  let scope;
  function clear() {
    entries.clear();
    scope = undefined;
  }
  async function read(path) {
    if (!allowed.has(path)) throw new Error('Unsupported lookup');
    const current = getScope();
    if (current !== scope) {
      clear();
      scope = current;
    }
    let entry = entries.get(path);
    if (!entry || now() >= entry.expires) {
      entry = { promise: load(path), expires: now() + 30000 };
      entries.set(path, entry);
    }
    try {
      const data = await entry.promise;
      if (getScope() !== current) throw new Error('Session changed');
      return structuredClone(data);
    } catch (error) {
      if (entries.get(path) === entry) entries.delete(path);
      throw error;
    }
  }
  return { read, clear };
}
