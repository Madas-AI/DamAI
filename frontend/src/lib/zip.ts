/** ZIP без сжатия из текстовых файлов: в таком виде Pyodide принимает стандартную библиотеку Python. */
const TABLE = Uint32Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0 })
const crc32 = (b: Uint8Array) => { let c = 0xffffffff; for (const x of b) c = TABLE[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0 }

export function storeZip(files: Record<string, string>): Blob {
  const enc = new TextEncoder()
  const parts: Uint8Array<ArrayBuffer>[] = [], central: Uint8Array<ArrayBuffer>[] = []
  let offset = 0, size = 0
  for (const [path, text] of Object.entries(files)) {
    const name = enc.encode(path), body = enc.encode(text), crc = crc32(body)
    const head = (sig: number, extra: number) => { const v = new DataView(new ArrayBuffer(extra)); v.setUint32(0, sig, true); return v }
    const common = (v: DataView, at: number) => { v.setUint16(at, 20, true); v.setUint16(at + 2, 0x800, true); v.setUint16(at + 8, 0x5c21, true); v.setUint32(at + 10, crc, true); v.setUint32(at + 14, body.length, true); v.setUint32(at + 18, body.length, true); v.setUint16(at + 22, name.length, true) }
    const local = head(0x04034b50, 30); common(local, 4)
    const entry = head(0x02014b50, 46); entry.setUint16(4, 20, true); common(entry, 6); entry.setUint32(42, offset, true)
    parts.push(new Uint8Array(local.buffer), name, body)
    central.push(new Uint8Array(entry.buffer), name)
    offset += 30 + name.length + body.length
    size += 46 + name.length
  }
  const end = new DataView(new ArrayBuffer(22)), n = Object.keys(files).length
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, n, true); end.setUint16(10, n, true); end.setUint32(12, size, true); end.setUint32(16, offset, true)
  return new Blob([...parts, ...central, new Uint8Array(end.buffer)])
}
