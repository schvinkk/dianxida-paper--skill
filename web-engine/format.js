/* PaperForge Web Engine · format.js —— 学校规则排版（浏览器端）
 *
 * 只做「格式」：字体/字号/行距/缩进/对齐/标题层级/页面设置，文字内容一字不改。
 * 排版后会用 extractDocxParagraphs() 比对原文，文本有任何差异就退回原文件（抛错），
 * 所以不会出现「排完版正文被吃掉」这种事。
 *
 * 规则来自真实学校的排版要求（字号用 half-point：24 = 小四 12pt，28 = 四号 14pt，32 = 三号 16pt）。
 */
import { readZip, readZipEntry, zipStore, extractDocxParagraphs, DocxError } from "./docx.js";

export const SCHOOL_PROFILES = {
  dxat: {
    key: "dxat",
    label: "滇西应用技术大学",
    body: { eastAsia: "宋体", ascii: "Times New Roman", size: 24, line: 360, firstLineChars: 200, jc: "both" },
    h1: { eastAsia: "黑体", ascii: "Times New Roman", size: 32, jc: "center", before: 240, after: 240, bold: false },
    h2: { eastAsia: "黑体", ascii: "Times New Roman", size: 28, jc: "left", before: 180, after: 120, bold: false },
    h3: { eastAsia: "黑体", ascii: "Times New Roman", size: 24, jc: "left", before: 120, after: 60, bold: false },
    title: { eastAsia: "黑体", ascii: "Times New Roman", size: 36, jc: "center", before: 0, after: 240, bold: true },
    caption: { eastAsia: "宋体", ascii: "Times New Roman", size: 21, jc: "center", before: 60, after: 60, bold: false },
    refs: { eastAsia: "宋体", ascii: "Times New Roman", size: 21, line: 300, jc: "left" },
    page: { w: 11906, h: 16838, top: 1440, bottom: 1440, left: 1800, right: 1440 },
  },
  generic: {
    key: "generic",
    label: "通用中文学位论文",
    body: { eastAsia: "宋体", ascii: "Times New Roman", size: 24, line: 360, firstLineChars: 200, jc: "both" },
    h1: { eastAsia: "黑体", ascii: "Times New Roman", size: 30, jc: "center", before: 240, after: 180, bold: false },
    h2: { eastAsia: "黑体", ascii: "Times New Roman", size: 28, jc: "left", before: 180, after: 120, bold: false },
    h3: { eastAsia: "黑体", ascii: "Times New Roman", size: 24, jc: "left", before: 120, after: 60, bold: false },
    title: { eastAsia: "黑体", ascii: "Times New Roman", size: 36, jc: "center", before: 0, after: 240, bold: true },
    caption: { eastAsia: "宋体", ascii: "Times New Roman", size: 21, jc: "center", before: 60, after: 60, bold: false },
    refs: { eastAsia: "宋体", ascii: "Times New Roman", size: 21, line: 300, jc: "left" },
    page: { w: 11906, h: 16838, top: 1440, bottom: 1440, left: 1440, right: 1440 },
  },
};

const H1_RE = /^\s*(第\s*[一二三四五六七八九十百零〇\d]+\s*[章节篇]|摘\s*要|abstract|目\s*录|参\s*考\s*文\s*献|致\s*谢|结\s*论|引\s*言|附\s*录)/i;
const H2_RE = /^\s*(\d+\.\d+)(?!\.\d)\s*[^\d]?/;
const H3_RE = /^\s*\d+\.\d+\.\d+/;
const H2_CN_RE = /^\s*[一二三四五六七八九十]+[、.．]\s*\S/;
const CAPTION_RE = /^\s*(图|表|figure|table)\s*\d+/i;
const REF_RE = /^\s*\[\d{1,3}\]/;
const NUM_H1_RE = /^\s*\d+\s*[、.．]?\s*[\u4e00-\u9fff][^，。；]{1,20}$/;

function rPr(style, bold) {
  const b = bold || style.bold ? "<w:b/>" : "";
  return `<w:rPr><w:rFonts w:ascii="${style.ascii}" w:hAnsi="${style.ascii}" w:eastAsia="${style.eastAsia}"/>` +
    `${b}<w:sz w:val="${style.size}"/><w:szCs w:val="${style.size}"/></w:rPr>`;
}

function pPr(style, opts) {
  const o = opts || {};
  const spacing = `<w:spacing w:before="${o.before || 0}" w:after="${o.after || 0}"` +
    (o.line ? ` w:line="${o.line}" w:lineRule="auto"` : "") + "/>";
  const ind = o.firstLineChars ? `<w:ind w:firstLineChars="${o.firstLineChars}" w:firstLine="${Math.round(o.firstLineChars * 2.4)}"/>` : "";
  const out = o.outline != null ? `<w:outlineLvl w:val="${o.outline}"/>` : "";
  return `<w:pPr>${spacing}${ind}<w:jc w:val="${style.jc || "both"}"/>${out}</w:pPr>`;
}

function classify(text, index) {
  const t = String(text || "").trim();
  if (!t) return "empty";
  /* 第一段短的当论文题目（大多数 Word 稿第一段就是标题） */
  if (index === 0 && t.length <= 40 && !/[，。；]/.test(t)) return "title";
  if (REF_RE.test(t)) return "refs";
  if (CAPTION_RE.test(t) && t.length <= 60) return "caption";
  if (H3_RE.test(t) && t.length <= 60) return "h3";
  if (H2_RE.test(t) && t.length <= 60) return "h2";
  if (H2_CN_RE.test(t) && t.length <= 40) return "h2";
  if (H1_RE.test(t) && t.length <= 60) return "h1";
  if (NUM_H1_RE.test(t)) return "h1";
  return "body";
}

function innerText(xml) {
  let out = "";
  const re = /<w:t(?:\s[^>]*)?>([\s\S]*?)<\/w:t>/g;
  let m;
  while ((m = re.exec(xml)) !== null) out += m[1];
  return out.replace(/<[^>]+>/g, "");
}

function rewriteParagraph(xml, profile, stats, index) {
  const text = innerText(xml);
  const kind = classify(text, index);
  stats[kind] = (stats[kind] || 0) + 1;
  if (kind === "empty") return xml;

  let pStyle;
  let runStyle;
  if (kind === "title") { pStyle = pPr(profile.title, { before: 0, after: profile.title.after, line: 360 }); runStyle = rPr(profile.title); }
  else if (kind === "h1") { pStyle = pPr(profile.h1, { before: profile.h1.before, after: profile.h1.after, line: 360, outline: 0 }); runStyle = rPr(profile.h1); }
  else if (kind === "h2") { pStyle = pPr(profile.h2, { before: profile.h2.before, after: profile.h2.after, line: 360, outline: 1 }); runStyle = rPr(profile.h2); }
  else if (kind === "h3") { pStyle = pPr(profile.h3, { before: profile.h3.before, after: profile.h3.after, line: 360, outline: 2 }); runStyle = rPr(profile.h3); }
  else if (kind === "caption") { pStyle = pPr(profile.caption, { before: 60, after: 60, line: 300 }); runStyle = rPr(profile.caption); }
  else if (kind === "refs") { pStyle = pPr(profile.refs, { line: profile.refs.line }); runStyle = rPr(profile.refs); }
  else { pStyle = pPr(profile.body, { line: profile.body.line, firstLineChars: profile.body.firstLineChars }); runStyle = rPr(profile.body); }

  /* 去掉原有的段落属性与选区，换成规则里的；段落文本（w:t）一个字不碰 */
  let out = xml.replace(/<w:pPr>[\s\S]*?<\/w:pPr>/, "");
  /* 保留分页符 <w:br w:type="page"/> 与节属性 */
  const breaks = [];
  out = out.replace(/<w:br[^>]*w:type="page"[^>]*\/>/g, (m) => { breaks.push(m); return ""; });
  out = out.replace(/<w:r(?:\s[^>]*)?>[\s\S]*?<\/w:r>/g, (run) => {
    const noProp = run.replace(/<w:rPr>[\s\S]*?<\/w:rPr>/, "");
    return noProp.replace(/^<w:r(\s[^>]*)?>/, (head) => head + runStyle);
  });
  out = out.replace(/^<w:p(\s[^>]*)?>/, (head) => head + pStyle);
  breaks.forEach((b) => { out = out.replace(/<\/w:p>$/, b + "</w:p>"); });
  return out;
}

function patchSection(xml, page) {
  let out = xml;
  if (/<w:pgSz[^>]*\/>/.test(out)) {
    out = out.replace(/<w:pgSz[^>]*\/>/, `<w:pgSz w:w="${page.w}" w:h="${page.h}"/>`);
  }
  const mar = `<w:pgMar w:top="${page.top}" w:right="${page.right}" w:bottom="${page.bottom}" w:left="${page.left}" w:header="851" w:footer="992" w:gutter="0"/>`;
  if (/<w:pgMar[^>]*\/>/.test(out)) out = out.replace(/<w:pgMar[^>]*\/>/, mar);
  return out;
}

/* 主入口：bytes 进、bytes 出。profileKey: dxat | generic */
export async function applySchoolRules(bytes, profileKey) {
  const profile = SCHOOL_PROFILES[profileKey] || SCHOOL_PROFILES.generic;
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const entries = await readZip(u8);
  if (!entries["word/document.xml"]) throw new DocxError("Word 文档缺少正文结构，无法解析");

  const dec = new TextDecoder("utf-8");
  const enc = new TextEncoder();
  const docXml = dec.decode(await readZipEntry(u8, entries["word/document.xml"]));
  const stats = {};
  let touched = 0;
  let idx = -1;
  let out = docXml.replace(/<w:p(?:\s[^>]*)?>[\s\S]*?<\/w:p>/g, (m) => {
    touched += 1;
    if (innerText(m).trim()) idx += 1;
    return rewriteParagraph(m, profile, stats, innerText(m).trim() ? idx : -1);
  });
  out = patchSection(out, profile.page);

  /* 重新打包：document.xml 换掉，其它条目原样搬运（图片、样式、关系都保留） */
  const files = [];
  for (const [name] of Object.entries(entries)) {
    if (name === "word/document.xml") continue;
    const data = await readZipEntry(u8, entries[name]);
    files.push({ name, data });
  }
  files.push({ name: "word/document.xml", data: enc.encode(out) });
  const newBytes = zipStore(files);

  /* 文本一致性校验：排完版抽一次正文，必须和原文完全一致，否则拒绝输出 */
  const before = await extractDocxParagraphs(u8);
  const after = await extractDocxParagraphs(newBytes);
  if (before.join("\n") !== after.join("\n")) {
    throw new DocxError("排版后正文与原文不一致，已中止（不会输出被改动的文件）");
  }

  return {
    bytes: newBytes,
    profile: profile.key,
    profileLabel: profile.label,
    paragraphs: touched,
    counts: {
      title: stats.title || 0, h1: stats.h1 || 0, h2: stats.h2 || 0, h3: stats.h3 || 0,
      body: stats.body || 0, caption: stats.caption || 0, refs: stats.refs || 0,
    },
    page: profile.page,
    textUnchanged: true,
  };
}

export const FORMAT_RULES_TEXT = [
  "正文：宋体 / Times New Roman，小四（12pt），1.5 倍行距，首行缩进 2 字符，两端对齐",
  "一级标题（第 X 章 / 摘要 / 目录 / 参考文献 / 致谢）：黑体 三号（16pt）居中",
  "二级标题（1.1 / 一、）：黑体 四号（14pt）左对齐",
  "三级标题（1.1.1）：黑体 小四（12pt）左对齐",
  "图/表题注：宋体 五号（10.5pt）居中；参考文献条目：宋体 五号 左对齐、行距 1.25",
  "页面：A4，上下 2.54cm，左 3.17cm（dxat）/ 2.54cm（generic），右 2.54cm",
];
