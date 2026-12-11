/** Presentation copy only: original workflows, values and provenance stay intact. */
export function displayProfileText(value) {
  const text = String(value ?? '');
  // URLs are provenance, not decorative labels. Never rewrite a link target.
  return text.split(/(https?:\/\/[^\s<>"')\]]+)/gi).map(part => {
    if (/^https?:\/\//i.test(part)) return part;
    return part
      .replace(/\bwith\s+PixelArtistry\s+workflow\s+\d+\s*,\s*/gi, 'with ')
      .replace(/\(\s*(?:by\s+)?PixelArtistry\s*\)/gi, '')
      .replace(/\b(?:by|credits?\s*(?:to|:))\s+PixelArtistry\b\s*[·:|–—-]?\s*/gi, '')
      .replace(/\bPixelArtistry(?:['’]s)?(?=$|[\W_])(?:\s*[·:|–—-]\s*|[_ \t]*)/gi, '');
  }).join('').trim();
}
