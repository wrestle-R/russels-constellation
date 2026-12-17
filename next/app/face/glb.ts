// Reject an HTML fallback, a truncated transfer or a stale format before
// passing the response to the WebGL loader. GLB fields are little endian.
export function isPortraitGlb(bytes: ArrayBuffer) {
  if (bytes.byteLength < 20) return false;
  const header = new DataView(bytes);
  return (
    header.getUint32(0, true) === 0x46546c67 && // glTF
    header.getUint32(4, true) === 2 &&
    header.getUint32(8, true) === bytes.byteLength &&
    header.getUint32(12, true) > 0 &&
    header.getUint32(12, true) <= bytes.byteLength - 20 &&
    header.getUint32(16, true) === 0x4e4f534a // JSON
  );
}
