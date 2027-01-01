/* PaperForge Web Engine · rewrite.js
 * 与 paperforge/rewrite.py 同口径的本地规则改写（语言润色）：
 * 只改表达，保护引号内容、引用标注、数字带单位、网址邮箱、英文术语与公式。
 * 红线：不提供“AI 代写”，不承诺“保证通过查重/降低 AI 率”。
 */

import { detectHeuristic } from "./aigc.js";

export const MODES = ["light", "balanced", "deep"];

export const PHRASE_RULES = [
  ["综上所述", ["总体来看", "综合来看"], "弱化模板化总结词"],
  ["由此可见", ["据此可以判断", "从这个角度看"], "弱化模板化推断词"],
  ["值得注意的是", ["需要关注的是", "还应看到"], "弱化模板化提示词"],
  ["总而言之", ["总体而言", "概括来看"], "弱化模板化总结词"],
  ["显著提升", ["明显提高", "有较明显提升"], "表达更平实"],
  ["显著提高", ["明显提高", "有较明显提高"], "表达更平实"],
  ["显著改善", ["明显改善", "有所改善"], "表达更平实"],
  ["具有重要的现实意义", ["对现实实践有参考价值"], "减少空泛拔高"],
  ["具有重要的理论意义", ["对相关理论研究有参考价值"], "减少空泛拔高"],
  ["进行实验", ["开展实验"], "动词搭配更自然"],
  ["进行分析", ["开展分析"], "动词搭配更自然"],
  ["进行研究", ["开展研究"], "动词搭配更自然"],
  ["进行对比", ["开展对比"], "动词搭配更自然"],
  ["进行讨论", ["展开讨论"], "动词搭配更自然"],
  ["在当今社会", ["在当前背景下"], "减少宏大铺垫"],
  ["随着时代的变迁", ["随着外部条件变化"], "减少套话"],
  ["至关重要", ["十分关键", "很关键"], "表达更平实"],
  ["不可忽视", ["不容忽略", "需要重视"], "表达更平实"],
  ["大量研究表明", ["已有较多研究指出", "多项研究显示"], "弱化笼统引证"],
  ["国内外学者普遍认为", ["不少研究者认为", "学界多认为"], "弱化笼统引证"],
  ["取得了良好的效果", ["效果较为理想", "效果符合预期"], "减少空泛评价"],
  ["具有一定的参考价值", ["可供参考", "有参考意义"], "表达更简洁"],
  ["本文旨在", ["本文希望", "本文尝试"], "减少模板化开篇"],
  ["本文主要研究", ["本文重点考察", "本文聚焦"], "减少模板化开篇"],
  ["从整体上看", ["总体而言", "整体来看"], "弱化套话"],
  ["在一定程度上", ["在某种程度上", "部分地"], "弱化套话"],
  ["进一步地", ["进一步来看", "在此基础上"], "减少重复连接"],
  ["与此同时", ["同时", "在此同时"], "减少重复连接"],
  ["也就是说", ["换言之", "即"], "表达更简洁"],
  ["为了更好地", ["为更有效地", "为更好地"], "细化表达"],
  ["得到了广泛的应用", ["被广泛使用", "应用较为普遍"], "表达更平实"],
  ["起到了积极的作用", ["产生了积极作用", "发挥了正面作用"], "表达更平实"],
  ["存在一定的问题", ["存在一些问题", "尚有不足"], "表达更简洁"],
  ["不容乐观", ["仍不理想", "仍待改善"], "表达更平实"],
];

const PROTECT_RE = new RegExp(
  "“[^”]{1,200}”|「[^」]{1,200}」|『[^』]{1,200}』|\"[^\"]{1,200}\"|" +
  "\\[\\d+(?:\\s*[-–,，]\\s*\\d+)*\\]|［\\d+(?:\\s*[-–,，]\\s*\\d+)*］|" +
  "[（(][^（）()]{0,36}(?:19|20)\\d{2}[a-z]?[^（）()]{0,18}[）)]|" +
  "\\$[^$]{1,120}\\$|" +
  "(?:https?://|www\\.)[^\\s，。；]+|[\\w.+-]+@[\\w-]+(?:\\.[\\w-]+)+|" +
  "\\d+(?:\\.\\d+)?(?:\\s*%|％|\\s*(?:mg|kg|mL|ml|L|cm|mm|km|m|s|min|h|Pa|kPa|MPa|Hz|℃|mmol|μmol|mg/kg))?|" +
  "[A-Za-z][A-Za-z0-9._\\-]{1,}",
  "g"
);

const SENTENCE_RE = /[^。！？!?；;\n]+[。！？!?；;]?/g;
const PH_BASE = 0xE000;
const PH_END = 0xE001;
const tokenRe = () => new RegExp(phChar(PH_BASE) + "(\\d+)" + phChar(PH_END), "g");

function phChar(code) {
  return String.fromCharCode(code);
}

export function protect(text) {
  const tokens = [];
  const out = String(text).replace(PROTECT_RE, (m) => {
    tokens.push(m);
    return phChar(PH_BASE) + (tokens.length - 1) + phChar(PH_END);
  });
  return { protectedText: out, tokens };
}

export function restore(text, tokens) {
  return String(text).replace(/\uE000(\d+)\uE001/g, (m, idx) => {
    const i = Number(idx);
    return i >= 0 && i < tokens.length ? tokens[i] : m;
  });
}

const display = (text) => String(text).replace(/\uE000\d+\uE001/g, "〔受保护片段〕");

const MAX_PHRASE_CHANGES = { light: 1, balanced: 2, deep: 4 };

function rewriteSentence(sentence, mode, counter, changes) {
  let out = sentence;
  let phraseChanges = 0;
  for (const [original, variants, reason] of PHRASE_RULES) {
    if (out.indexOf(original) >= 0 && phraseChanges < MAX_PHRASE_CHANGES[mode]) {
      const replacement = variants[counter[0] % variants.length];
      counter[0] += 1;
      const next = out.split(original).join(replacement);
      if (next !== out) {
        changes.push({ type: "phrase", original, replacement, reason });
        out = next;
        phraseChanges += 1;
      }
    }
  }

  if (mode === "balanced" || mode === "deep") {
    if (out.length >= 46) {
      const next = out.replace(/，(?:同时|并且|此外|另外)，\s*(?=[\u4e00-\u9fff])/, "；");
      if (next !== out) {
        changes.push({
          type: "sentence_split",
          original: display(out).slice(0, 100),
          replacement: display(next).slice(0, 100),
          reason: "长句拆分，降低句式均匀度",
        });
        out = next;
      }
    }
    if (out.length >= 18) {
      const trimmed = out.replace(/[。！？!?；;]+$/, "");
      const m = /^([\u4e00-\u9fff]{2,12})对([\u4e00-\u9fff]{2,16})(?:产生|造成|带来)(?:了)?([\u4e00-\u9fff]{1,4}?)(影响|作用|效果)$/.exec(trimmed);
      if (m) {
        const endPunct = out.slice(trimmed.length);
        const next = `${m[2]}受到${m[1]}的${m[4]}${m[5]}${endPunct}`;
        if (next !== out) {
          changes.push({
            type: "voice",
            original: display(out).slice(0, 100),
            replacement: display(next).slice(0, 100),
            reason: "主被动语态转换",
          });
          out = next;
        }
      }
    }
  }
  return out;
}

/* 重复连接词多样化：同一段里连续两句都用同一个连接词时，第二处换个说法 */
const CONNECTIVE_ALT = {
  "因此": ["据此", "由此", "于是"],
  "但是": ["不过", "然而", "只是"],
  "然而": ["不过", "但", "可是"],
  "此外": ["另外", "与此同时", "还有一点"],
  "所以": ["因而", "这也意味着", "基于此"],
};

function diversifyConnectives(text, mode, changes) {
  if (mode === "light") return text;
  let out = text;
  for (const [word, alts] of Object.entries(CONNECTIVE_ALT)) {
    const idx = out.indexOf(word);
    if (idx < 0) continue;
    const second = out.indexOf(word, idx + word.length);
    if (second < 0) continue;
    const alt = alts[0];
    const next = out.slice(0, second) + alt + out.slice(second + word.length);
    if (next !== out) {
      changes.push({
        type: "connective",
        original: display(out).slice(Math.max(0, second - 20), second + 20),
        replacement: display(next).slice(Math.max(0, second - 20), second + 20),
        reason: `同一段重复使用「${word}」，替换为「${alt}」`,
      });
      out = next;
    }
  }
  return out;
}

const ENUM_TRANSFORM = (text) =>
  text.replace(
    /首先[，,]\s*([^；;。]{4,80})[；;]\s*其次[，,]\s*([^；;。]{4,80})[；;]\s*(?:再次|最后)[，,]\s*([^；;。]{4,120})。/,
    "先$1；进而$2；最终$3。"
  );

function rewriteParagraph(paragraph, mode, counter, changes) {
  if (!paragraph.trim()) return paragraph;
  let pre = paragraph;
  if (mode === "deep") {
    const next = ENUM_TRANSFORM(pre);
    if (next !== pre) {
      changes.push({
        type: "structure",
        original: "首先/其次/最后 模板列举",
        replacement: "先/进而/最终 自然衔接",
        reason: "打散工整的三段式模板结构",
      });
      pre = next;
    }
  }
  const { protectedText, tokens } = protect(pre);
  const sentences = protectedText.match(SENTENCE_RE);
  if (!sentences) return paragraph;
  let rewritten = sentences.map((s) => rewriteSentence(s, mode, counter, changes)).join("");
  rewritten = diversifyConnectives(rewritten, mode, changes);
  return restore(rewritten, tokens);
}

function countTokens(text) {
  const m = String(text).match(PROTECT_RE) || [];
  const map = new Map();
  for (const t of m) map.set(t, (map.get(t) || 0) + 1);
  return map;
}

function sameTokens(a, b) {
  if (a.size !== b.size) return false;
  for (const [k, v] of a) if (b.get(k) !== v) return false;
  return true;
}

export function rewriteTextLocal(text, mode = "balanced") {
  if (!MODES.includes(mode)) throw new Error(`不支持的改写模式：${mode}`);
  const source = String(text == null ? "" : text);
  const counter = [0];
  const changes = [];
  const parts = source.split(/(\n+)/);
  let changedParagraphs = 0;
  const output = parts.map((part) => {
    if (!part || !part.trim()) return part;
    const next = rewriteParagraph(part, mode, counter, changes);
    if (next !== part) changedParagraphs += 1;
    return next;
  });
  let rewritten = output.join("");

  /* 保护令牌完整性二次校验：改写前后所有受保护片段必须全部原样保留，否则回退原文。 */
  if (!sameTokens(countTokens(source), countTokens(rewritten))) {
    rewritten = source;
    changes.length = 0;
    changedParagraphs = 0;
  }

  const beforeScore = source.trim() ? detectHeuristic(source).score : 0;
  const afterScore = rewritten.trim() ? detectHeuristic(rewritten).score : 0;
  return {
    rewrittenText: rewritten,
    mode,
    engine: "local_rule",
    engineLabel: "本地规则改写",
    changed: rewritten !== source,
    changedParagraphs,
    changesCount: changes.length,
    changes: changes.slice(0, 80),
    stats: {
      charsBefore: source.length,
      charsAfter: rewritten.length,
      paragraphsBefore: source.split(/\n+/).filter((p) => p.trim()).length,
      paragraphsAfter: rewritten.split(/\n+/).filter((p) => p.trim()).length,
    },
    heuristics: {
      aigcBefore: beforeScore,
      aigcAfter: afterScore,
      note: "启发式分数变化不代表任何第三方检测结论",
    },
    disclaimers: [
      "改写结果仅为辅助表达建议，请逐句核对事实、术语、引用与数字是否被正确保留。",
      "不承诺“保证通过查重”或“保证降低 AI 率”，最终文本由用户负责。",
    ],
  };
}
