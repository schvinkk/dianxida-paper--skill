/* PaperForge Web Engine · docx.js
 * 纯浏览器/Node 通用的 .docx 读取与生成：
 *  - 读取：解析 ZIP 中央目录，用 DecompressionStream('deflate-raw') 解压，取 word/document.xml 正文；
 *    防护压缩炸弹（条目数 / 解压总量 / 压缩比）。
 *  - 生成：写出 STORE（不压缩）的最小 .docx，用于报告导出。
 * 零依赖，全程在内存中完成。
 */

const MAX_ENTRIES = 512;
const MAX_UNCOMPRESSED = 200 * 1024 * 1024;
const MAX_XML_BYTES = 80 * 1024 * 1024;
const MAX_RATIO = 120;

export class DocxError extends Error {}

const u16 = (dv, o) => dv.getUint16(o, true);
const u32 = (dv, o) => dv.getUint32(o, true);

async function inflateRaw(bytes) {
  if (typeof DecompressionStream === "undefined") {
    throw new DocxError("当前环境不支持解压 .docx，请粘贴文本或上传 .txt");
  }
  const ds = new DecompressionStream("deflate-raw");
  const stream = new Blob([bytes]).stream().pipeThrough(ds);
  const buf = await new Response(stream).arrayBuffer();
  return new Uint8Array(buf);
}

export async function readZip(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  // 找 EOCD
  let eocd = -1;
  const minPos = Math.max(0, u8.length - 65557);
  for (let i = u8.length - 22; i >= minPos; i--) {
    if (u8[i] === 0x50 && u8[i + 1] === 0x4b && u8[i + 2] === 0x05 && u8[i + 3] === 0x06) { eocd = i; break; }
  }
  if (eocd < 0) throw new DocxError("文件不是有效的 Word (.docx) 文档");
  const total = u16(dv, eocd + 10);
  let ptr = u32(dv, eocd + 16);
  if (total > MAX_ENTRIES) throw new DocxError("Word 文档内部结构异常（文件条目过多），已拒绝处理");
  const entries = {};
  for (let i = 0; i < total; i++) {
    if (u32(dv, ptr) !== 0x02014b50) break;
    const method = u16(dv, ptr + 10);
    const compSize = u32(dv, ptr + 20);
    const uncompSize = u32(dv, ptr + 24);
    const nameLen = u16(dv, ptr + 28);
    const extraLen = u16(dv, ptr + 30);
    const commentLen = u16(dv, ptr + 32);
    const localOff = u32(dv, ptr + 42);
    const name = new TextDecoder("utf-8").decode(u8.subarray(ptr + 46, ptr + 46 + nameLen));
    entries[name] = { method, compSize, uncompSize, localOff };
    ptr += 46 + nameLen + extraLen + commentLen;
  }
  return entries;
}

export async function readZipEntry(bytes, entry) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const off = entry.localOff;
  if (u32(dv, off) !== 0x04034b50) throw new DocxError("Word 文档内部结构损坏，无法解析");
  const nameLen = u16(dv, off + 26);
  const extraLen = u16(dv, off + 28);
  const start = off + 30 + nameLen + extraLen;
  const raw = u8.subarray(start, start + entry.compSize);
  if (entry.method === 0) return raw.slice();
  if (entry.method === 8) return await inflateRaw(raw);
  throw new DocxError("Word 文档使用了不支持的压缩方式");
}

function xmlEntities(s) {
  return String(s)
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&apos;/g, "'")
    .replace(/&#(\d+);/g, (m, d) => String.fromCodePoint(Number(d)))
    .replace(/&#x([0-9a-fA-F]+);/g, (m, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&amp;/g, "&");
}

function paragraphText(xml) {
  // 去掉删除痕迹与域代码，只保留可见正文
  const cleaned = xml
    .replace(/<w:delText[\s\S]*?<\/w:delText>/g, "")
    .replace(/<w:instrText[\s\S]*?<\/w:instrText>/g, "")
    .replace(/<w:del[\s\S]*?<\/w:del>/g, "");
  let out = "";
  const re = /<w:t(?:\s[^>]*)?>([\s\S]*?)<\/w:t>|<m:t(?:\s[^>]*)?>([\s\S]*?)<\/m:t>|<w:tab\/>|<w:br\/>|<w:cr\/>/g;
  let m;
  while ((m = re.exec(cleaned)) !== null) {
    if (m[1] !== undefined) out += xmlEntities(m[1]);
    else if (m[2] !== undefined) out += xmlEntities(m[2]);
    else out += m[0] === "<w:tab/>" ? "\t" : "\n";
  }
  return out;
}

/* 提取 .docx 正文段落（保留顺序；表格单元格内的段落也会被取出）。 */
export async function extractDocxParagraphs(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const entries = await readZip(u8);
  const names = Object.keys(entries);
  if (!entries["word/document.xml"] || !entries["[Content_Types].xml"]) {
    throw new DocxError("Word 文档缺少正文结构，无法解析");
  }
  let totalUncompressed = 0;
  let totalXml = 0;
  for (const n of names) {
    const e = entries[n];
    totalUncompressed += Math.max(0, e.uncompSize);
    if (n.startsWith("word/") && n.endsWith(".xml")) totalXml += e.uncompSize;
    if (e.compSize > 0 && e.uncompSize > 8 * 1024 * 1024 && e.uncompSize / e.compSize > MAX_RATIO) {
      throw new DocxError("Word 文档压缩比异常（疑似压缩炸弹），已拒绝处理");
    }
  }
  if (totalUncompressed > MAX_UNCOMPRESSED) throw new DocxError("Word 文档解压后体积过大，已拒绝处理");
  if (totalXml > MAX_XML_BYTES) throw new DocxError("Word 文档解压后体积过大，已拒绝处理");

  const xmlBytes = await readZipEntry(u8, entries["word/document.xml"]);
  const xml = new TextDecoder("utf-8").decode(xmlBytes);
  const bodyMatch = /<w:body(?:\s[^>]*)?>([\s\S]*)<\/w:body>/.exec(xml);
  const body = bodyMatch ? bodyMatch[1] : xml;

  const paragraphs = [];
  const pRe = /<w:p(?:\s[^>]*)?>([\s\S]*?)<\/w:p>/g;
  let m;
  while ((m = pRe.exec(body)) !== null) {
    const txt = paragraphText(m[1]).replace(/[ \t\u3000]+/g, " ").trim();
    if (txt) paragraphs.push(txt);
  }
  if (!paragraphs.length) throw new DocxError("Word 文档中没有可提取的文本内容");
  return paragraphs;
}

/* ---------------- 写 .docx（STORE，不压缩） ---------------- */

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[i] = c >>> 0;
  }
  return t;
})();

function crc32(u8) {
  let c = 0xffffffff;
  for (let i = 0; i < u8.length; i++) c = CRC_TABLE[(c ^ u8[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function esc(s) {
  return String(s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function zipStore(files) {
  const enc = new TextEncoder();
  const chunks = [];
  const central = [];
  let offset = 0;
  const dosTime = 0;
  const dosDate = ((2024 - 1980) << 9) | (1 << 5) | 1;
  for (const f of files) {
    const nameBytes = enc.encode(f.name);
    const data = f.data instanceof Uint8Array ? f.data : enc.encode(f.content);
    const crc = crc32(data);
    const local = new Uint8Array(30 + nameBytes.length);
    const dv = new DataView(local.buffer);
    dv.setUint32(0, 0x04034b50, true);
    dv.setUint16(4, 20, true);
    dv.setUint16(6, 0x0800, true); // UTF-8 名
    dv.setUint16(8, 0, true);      // STORE
    dv.setUint16(10, dosTime, true);
    dv.setUint16(12, dosDate, true);
    dv.setUint32(14, crc, true);
    dv.setUint32(18, data.length, true);
    dv.setUint32(22, data.length, true);
    dv.setUint16(26, nameBytes.length, true);
    dv.setUint16(28, 0, true);
    local.set(nameBytes, 30);
    chunks.push(local, data);
    central.push({ nameBytes, data, crc, offset });
    offset += local.length + data.length;
  }
  const centralChunks = [];
  let centralSize = 0;
  for (const c of central) {
    const head = new Uint8Array(46 + c.nameBytes.length);
    const dv = new DataView(head.buffer);
    dv.setUint32(0, 0x02014b50, true);
    dv.setUint16(4, 20, true);
    dv.setUint16(6, 20, true);
    dv.setUint16(8, 0x0800, true);
    dv.setUint16(10, 0, true);
    dv.setUint16(12, dosTime, true);
    dv.setUint16(14, dosDate, true);
    dv.setUint32(16, c.crc, true);
    dv.setUint32(20, c.data.length, true);
    dv.setUint32(24, c.data.length, true);
    dv.setUint16(28, c.nameBytes.length, true);
    dv.setUint32(42, c.offset, true);
    head.set(c.nameBytes, 46);
    centralChunks.push(head);
    centralSize += head.length;
  }
  const end = new Uint8Array(22);
  const dv = new DataView(end.buffer);
  dv.setUint32(0, 0x06054b50, true);
  dv.setUint16(8, central.length, true);
  dv.setUint16(10, central.length, true);
  dv.setUint32(12, centralSize, true);
  dv.setUint32(16, offset, true);
  return concat([...chunks, ...centralChunks, end]);
}

function concat(parts) {
  const len = parts.reduce((n, p) => n + p.length, 0);
  const out = new Uint8Array(len);
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out;
}

/* 由段落生成最小可打开的 .docx（中文正文用宋体，标题加粗）。 */
export function buildDocx(blocks) {
  const list = (blocks || []).map((b) => (typeof b === "string" ? { text: b } : b || {}));
  const body = list.map((b) => {
    const text = esc(b.text || "");
    if (!text) return "";
    const style = b.heading
      ? '<w:pStyle w:val="Heading1"/>'
      : "";
    const rpr = b.bold || b.heading
      ? '<w:rPr><w:b/><w:sz w:val="' + (b.heading ? 32 : 21) + '"/></w:rPr>'
      : '<w:rPr><w:sz w:val="21"/></w:rPr>';
    return `<w:p><w:pPr>${style}</w:pPr><w:r>${rpr}<w:t xml:space="preserve">${text}</w:t></w:r></w:p>`;
  }).join("");

  const documentXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    '<w:body>' + body + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>' +
    '</w:body></w:document>';

  const contentTypes = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
    '</Types>';

  const rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>' +
    '</Relationships>';

  return zipStore([
    { name: "[Content_Types].xml", content: contentTypes },
    { name: "_rels/.rels", content: rels },
    { name: "word/document.xml", content: documentXml },
  ]);
}
