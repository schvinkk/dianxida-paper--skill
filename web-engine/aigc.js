/* PaperForge Web Engine · aigc.js
 * 与 paperforge/aigc.py 的本地可解释启发式 2.0 同口径：
 * 模板句式、连接词密度、句长分布（CV / burstiness）、词汇丰富度、段落均匀度、证据密度等。
 * 声明：这是文本风格特征参考分，不是任何官方 AIGC 检测结论。
 */

export const AIGC_ENGINE_VERSION = "aigc-heuristic-2.0";

const TEMPLATE_PATTERNS = [
  ["随着[^，。；\n]{1,24}的(?:快速)?(?:发展|进步|普及|推进)", "“随着……的发展”式开头", 2.5],
  ["综上所述", "“综上所述”过渡句", 2.0],
  ["总而言之", "“总而言之”总结句", 2.2],
  ["由此可见", "“由此可见”推断句", 1.8],
  ["值得注意的是", "“值得注意的是”提示句", 1.6],
  ["首先.{0,60}其次.{0,60}(?:最后|再次)", "“首先—其次—最后”模板结构", 4.0],
  ["一方面.{0,70}另一方面", "“一方面—另一方面”对举结构", 2.8],
  ["不仅.{0,40}(?:而且|更是|还).{0,50}", "“不仅……而且/更是”递进套式", 1.8],
  ["(?:本文将|本章将|本节将).{0,30}(?:探讨|分析|研究|介绍)", "“本文将……”式预告句", 2.2],
  ["在当今社会|在现代社会|随着时代的变迁", "宏大背景铺垫", 2.5],
  ["具有重要的(?:理论意义|现实意义|实践意义)", "空泛意义拔高", 2.2],
  ["为[^，。]{1,20}提供了(?:新的)?(?:思路|参考|借鉴|启示)", "空泛价值陈述", 1.6],
  ["赋能|抓手|闭环|底层逻辑|多维度|全方位|深度融合|持续发力", "抽象黑话/套话", 1.5],
  ["显著(?:提升|提高|改善|增强)|至关重要|不可忽视|日益凸显", "高频评价性副词", 1.0],
].map(([p, label, weight]) => [new RegExp(p, "g"), label, weight]);

const AI_LEXICON = [
  "深度探讨", "全面剖析", "系统梳理", "有效提升", "重要意义", "核心要素",
  "关键路径", "协同发展", "多元融合", "创新驱动", "高质量发展", "时代背景",
];

const EVIDENCE_RE = /(?:\d+(?:\.\d+)?\s*(?:%|％|倍|mg|kg|ml|mL|℃|cm|mm|km|s|min|h|元|篇|人|例|组|次))|(?:(?:19|20)\d{2}\s*年)|(?:\[\d+\]|［\d+］|[（(][^（）()]{0,24}(?:19|20)\d{2}[^（）()]{0,12}[）)])/g;
const FIRST_PERSON_RE = /我们|本人|笔者|本实验|本次实验|实验数据|调研发现|问卷显示/g;
const NUMBER_RE = /\d+(?:\.\d+)?/g;
const SENT_SPLIT_RE = /[。！？!?；;]+\s*|\n+/;
const AI_PHRASE_RE = /不仅.{0,40}而且|一方面.{0,70}另一方面|首先.{0,60}其次|综上所述|由此可见|随着.{0,24}的发展/g;
const CONNECTOR_RE = /首先|其次|再次|最后|此外|同时|然而|因此|综上|总而言之|由此可见|值得注意的是|一方面|另一方面|不仅|而且|更是|另外|总之|换言之|基于此/g;
const FIGURE_TABLE_RE = /(?:表|图|table|figure)\s*\d+(?:[-.]\d+)?/gi;
const CITATION_MARK_RE = /(?:\[\d+(?:\s*[-,，]\s*\d+)*\]|［\d+］|[（(][^（）()]{0,28}(?:19|20)\d{2}[a-z]?[^（）()]{0,12}[）)]|doi\s*[:：]?\s*10\.\d{4,9}\/\S+|https?:\/\/\S+)/gi;

const count = (re, text) => (String(text).match(re) || []).length;
const round = (x, d) => {
  const f = Math.pow(10, d == null ? 1 : d);
  return Math.round(x * f) / f;
};
const noSpaceLen = (s) => String(s).replace(/\s/g, "").length;

function sentences(text) {
  return String(text).split(SENT_SPLIT_RE).map((s) => s.trim()).filter((s) => s.length >= 6);
}

function countPhraseHits(text) {
  let hits = 0;
  const labels = [];
  for (const [re, label, weight] of TEMPLATE_PATTERNS) {
    const found = (String(text).match(re) || []).length;
    if (found) {
      hits += Math.round(found * weight);
      labels.push(label);
    }
  }
  return { hits, labels };
}

function bandOf(score) {
  if (score < 35) return ["low", "低疑似"];
  if (score < 65) return ["medium", "中疑似"];
  return ["high", "高疑似"];
}

function paragraphAnalysis(p) {
  const sents = sentences(p);
  if (!sents.length) return { score: 0, reasons: [], suggestions: [] };
  const { hits: templateHits, labels: templateLabels } = countPhraseHits(p);
  const evidence = count(EVIDENCE_RE, p);
  const firstPerson = count(FIRST_PERSON_RE, p);
  const aiPhrases = count(AI_PHRASE_RE, p);
  const connectors = count(CONNECTOR_RE, p);
  const lengths = sents.map(noSpaceLen);
  const avgLen = lengths.reduce((a, b) => a + b, 0) / lengths.length;
  let cv = 0.45, burstiness = 0;
  if (lengths.length >= 2) {
    const mean = avgLen;
    const std = Math.sqrt(lengths.reduce((a, x) => a + (x - mean) ** 2, 0) / lengths.length);
    cv = mean ? std / mean : 1.0;
    burstiness = std + mean ? (std - mean) / (std + mean) : 0;
  }
  let score = 15.0;
  const reasons = [];
  const suggestions = [];
  if (templateHits >= 2) {
    score += Math.min(34, templateHits * 4.2);
    reasons.push("模板化表达：" + templateLabels.slice(0, 4).join("、"));
  }
  if (connectors >= 4) {
    score += Math.min(8, connectors * 1.2);
    reasons.push(`连接/过渡词偏密（${connectors} 处），行文偏套路化`);
  }
  if (aiPhrases >= 2) {
    score += Math.min(14, aiPhrases * 3.0);
    reasons.push(`出现 ${aiPhrases} 处工整对举/连接套式`);
  }
  if (lengths.length >= 4 && cv < 0.28) {
    score += 12;
    reasons.push("句长分布过于均匀，节奏缺少变化");
  }
  if (lengths.length >= 4 && burstiness < -0.12) {
    score += 4;
    reasons.push("句长突发性偏低，长短句缺乏自然起伏");
  }
  if (avgLen > 42) {
    score += 8;
    reasons.push("平均句偏长且结构复杂");
  }
  if (evidence === 0) {
    score += 10;
    reasons.push("缺少具体数据、年份或引用支撑");
  } else {
    score -= Math.min(22, evidence * 5.5 + firstPerson * 2.0);
  }
  if (firstPerson) score -= Math.min(8, firstPerson * 2.5);
  score = round(Math.max(0, Math.min(100, score)), 1);

  if (templateLabels.length) suggestions.push("把模板化连接词换成与上下文事实直接衔接的表述");
  if (evidence === 0) suggestions.push("补充实验数据、样本量、时间范围或具体文献引用");
  if (lengths.length >= 4 && cv < 0.28) suggestions.push("调整长短句搭配，避免每句长度接近");
  if (aiPhrases) suggestions.push("拆开过于工整的并列/对举句，用自然逻辑过渡");
  if (connectors >= 4) suggestions.push("减少“首先/其次/此外/因此”等高频过渡词，让论证关系由事实本身衔接");
  if (!suggestions.length) suggestions.push("可加入本研究的具体观察或限定条件，增强个性化论证");

  return {
    score,
    reasons: reasons.slice(0, 5),
    suggestions: suggestions.slice(0, 4),
    features: {
      sentenceCount: sents.length,
      avgSentenceLength: round(avgLen, 1),
      sentenceLengthCV: round(cv, 3),
      burstiness: round(burstiness, 3),
      connectorCount: connectors,
      evidenceCount: evidence,
    },
  };
}

/* 主入口：与 Python 版 detect_heuristic 同结构输出。 */
export function detectHeuristic(text) {
  const raw = String(text || "");
  const norm = raw.replace(/\s/g, "");
  const wordCount = norm.length;
  if (!wordCount) throw new Error("没有可分析的文本");

  let paragraphs = raw.split(/\n+/).map((p) => p.trim()).filter((p) => p.length >= 20);
  if (!paragraphs.length) paragraphs = [raw.trim()];
  const sents = sentences(raw);
  const paraCount = Math.max(1, paragraphs.length);

  const { hits: templateHits, labels: templateLabels } = countPhraseHits(raw);
  const lexiconHits = AI_LEXICON.reduce((n, w) => n + raw.split(w).length - 1, 0);
  const evidenceHits = count(EVIDENCE_RE, raw);
  const numberHits = count(NUMBER_RE, raw);
  const firstPersonHits = count(FIRST_PERSON_RE, raw);
  const enumerationHits = count(/(?:第[一二三四五六七八九十][，,、]?|（\d+）|\d+[\.、])\s*[^\n]{4,40}(?:[；;。])/g, raw);
  const dashHits = raw.split("——").length - 1;
  const colonListHits = count(/[：:]\s*[^。\n]{2,20}[；;][^。\n]{2,20}/g, raw);
  const connectorCount = count(CONNECTOR_RE, raw);
  const connectorDensity = (connectorCount / Math.max(1, wordCount)) * 100;
  const figureTableHits = count(FIGURE_TABLE_RE, raw);
  const citationMarkerHits = count(CITATION_MARK_RE, raw);

  let lengths = sents.map(noSpaceLen);
  if (!lengths.length) lengths = [0];
  const avgLen = lengths.reduce((a, b) => a + b, 0) / lengths.length;
  let cv = 0.5, burstiness = 0;
  if (lengths.length >= 2) {
    const std = Math.sqrt(lengths.reduce((a, x) => a + (x - avgLen) ** 2, 0) / lengths.length);
    cv = avgLen ? std / avgLen : 1.0;
    burstiness = std + avgLen ? (std - avgLen) / (std + avgLen) : 0;
  }
  const longSentenceRatio = sents.length ? lengths.filter((n) => n > 55).length / lengths.length : 0;

  const zhChars = norm.replace(/[^\u4e00-\u9fff]/g, "");
  const bigrams = zhChars.length >= 60 ? Array.from({ length: zhChars.length - 1 }, (_, i) => zhChars.slice(i, i + 2)) : [];
  const lexicalDiversity = bigrams.length >= 30 ? new Set(bigrams).size / bigrams.length : null;

  const paraLengths = paragraphs.map(noSpaceLen).filter((n) => n >= 20);
  let paragraphLengthCV = null;
  if (paraLengths.length >= 4) {
    const pMean = paraLengths.reduce((a, b) => a + b, 0) / paraLengths.length;
    const pStd = Math.sqrt(paraLengths.reduce((a, x) => a + (x - pMean) ** 2, 0) / paraLengths.length);
    paragraphLengthCV = pMean ? pStd / pMean : 0;
  }

  const openings = paragraphs.filter((p) => noSpaceLen(p) >= 8).map((p) => noSpaceLen(p) >= 4 ? p.replace(/\s/g, "").slice(0, 4) : p);
  const openingRepeat = openings.length - new Set(openings).size;
  const openingRatio = openingRepeat / Math.max(1, openings.length);

  let symmetric = 0;
  for (let i = 0; i < lengths.length; i++) {
    for (let j = i + 1; j < lengths.length; j++) {
      if (Math.abs(lengths[i] - lengths[j]) <= Math.max(2, 0.1 * Math.max(lengths[i], lengths[j]))) symmetric += 1;
    }
  }
  const pairTotal = lengths.length >= 2 ? (lengths.length * (lengths.length - 1)) / 2 : 1;
  const symmetricRatio = symmetric / Math.max(1, pairTotal);

  const evidenceDensityPer100 = (evidenceHits / Math.max(1, wordCount)) * 100;
  const paragraphDensity = paraCount / Math.max(1, wordCount / 1000);

  const burstinessScore = sents.length >= 4 ? Math.min(4, Math.max(0, (-0.08 - burstiness) * 16)) : 0;
  const lexicalScore = lexicalDiversity !== null ? Math.min(4, Math.max(0, (0.78 - lexicalDiversity) * 20)) : 0;
  const connectorScore = wordCount >= 80 ? Math.min(6, connectorCount * 0.9) : Math.min(3, connectorCount * 0.6);
  const paragraphUniformityScore = paragraphLengthCV !== null ? Math.min(4, Math.max(0, (0.30 - paragraphLengthCV) * 20)) : 0;
  const verifiableRelief = Math.min(6, citationMarkerHits * 0.6 + figureTableHits * 1.2);

  const templateScore = Math.min(32, templateHits * 2.0);
  const lexiconScore = Math.min(12, lexiconHits * 2.0);
  const uniformityScore = sents.length >= 4 ? Math.max(0, Math.min(15, (0.42 - cv) * 42)) : 0;
  const symmetryScore = sents.length >= 4 ? Math.min(9, symmetricRatio * 11) : 0;
  const openingScore = Math.min(8, openingRatio * 14);
  const enumScore = Math.min(8, enumerationHits * 2.5);
  const patternScore = Math.min(6, (dashHits + colonListHits) * 0.9);
  const evidenceRelief = Math.min(
    24,
    evidenceDensityPer100 * 3.0 + Math.min(8, firstPersonHits * 1.6) + Math.min(5, numberHits * 0.25)
  );

  let rawScore =
    12.0 + templateScore + lexiconScore + uniformityScore + burstinessScore + lexicalScore +
    connectorScore + paragraphUniformityScore + symmetryScore + openingScore + enumScore + patternScore -
    evidenceRelief - verifiableRelief;
  if (avgLen > 48) rawScore += 4;
  if (avgLen < 14) rawScore -= 4;
  if (wordCount < 120) rawScore = Math.min(rawScore, 55);
  const score = round(Math.max(0, Math.min(100, rawScore)), 1);
  const [band, bandLabel] = bandOf(score);

  const signals = [
    { key: "template", label: "模板化连接/套式", score: round(templateScore, 1), impact: "up",
      description: `命中 ${templateHits} 处` + (templateLabels.length ? "：" + templateLabels.slice(0, 5).join("、") : "") },
    { key: "connector_density", label: "过渡词/连接词密度", score: round(connectorScore, 1), impact: "up",
      description: `命中 ${connectorCount} 处（每百字 ${round(connectorDensity, 1)} 处）；过多会显得套路化` },
    { key: "sentence_uniformity", label: "句长均匀度", score: round(uniformityScore, 1), impact: "up",
      description: `平均句长 ${round(avgLen, 1)} 字，变异系数 ${round(cv, 2)}（越低越均匀）` },
    { key: "burstiness", label: "句长节奏（Burstiness）", score: round(burstinessScore, 1), impact: "up",
      description: `burstiness=${round(burstiness, 2)}（越接近负值越机械；参考 GPTZero 等开源启发式）` },
    { key: "lexical_diversity", label: "词汇丰富度", score: round(lexicalScore, 1), impact: lexicalScore > 0 ? "up" : "down",
      description: lexicalDiversity !== null
        ? `汉字 bigram 去重率 ${round(lexicalDiversity, 2)}（越高越丰富）`
        : "文本过短，样本不足，本项不参与评分" },
    { key: "paragraph_uniformity", label: "段落长度均匀度", score: round(paragraphUniformityScore, 1), impact: "up",
      description: paragraphLengthCV !== null
        ? `段落长度变异系数 ${round(paragraphLengthCV, 2)}（越低越像统一模板生成）`
        : "段落数量不足，本项不参与评分" },
    { key: "parallelism", label: "对举/并列套式",
      score: round(Math.min(14, enumScore + symmetryScore + lexiconScore * 0.3), 1), impact: "up",
      description: `工整并列套式命中 ${Math.max(enumerationHits, count(AI_PHRASE_RE, raw))} 处，抽象词 ${lexiconHits} 个` },
    { key: "evidence", label: "具体证据密度", score: round(evidenceRelief + verifiableRelief, 1), impact: "down",
      description: `数据/年份/引用命中 ${evidenceHits} 处，第一人称研究表述 ${firstPersonHits} 处，` +
        `图表引用 ${figureTableHits} 处，参考文献/DOI/URL 标注 ${citationMarkerHits} 处（越多越降分）` },
    { key: "opening_variety", label: "段落开头多样性", score: round(openingScore, 1), impact: "up",
      description: `段落开头重复度 ${Math.round(openingRatio * 100)}%` },
  ];

  const paragraphResults = [];
  let offset = 0;
  for (const p of raw.split(/(\n+)/)) {
    if (!p.trim() || /^\n+$/.test(p)) { offset += p.length; continue; }
    const start = offset;
    offset += p.length;
    const cleaned = p.trim();
    if (noSpaceLen(cleaned) < 35) continue;
    if (/^(\[\d+\]|参考文献|关键词|Key\s*words|摘\s*要|Abstract)/i.test(cleaned)) continue;
    const pa = paragraphAnalysis(cleaned);
    if (pa.score >= 42) {
      paragraphResults.push({
        offset: start,
        length: cleaned.length,
        score: pa.score,
        risk: bandOf(pa.score)[1],
        excerpt: cleaned.slice(0, 90) + (cleaned.length > 90 ? "…" : ""),
        reasons: pa.reasons,
        suggestions: pa.suggestions,
      });
    }
  }
  paragraphResults.sort((a, b) => b.score - a.score);
  const highParagraphs = paragraphResults.slice(0, 5);

  const suggestions = [];
  if (templateScore >= 8 || connectorScore >= 4) suggestions.push("减少“首先/其次/最后、综上所述、由此可见、此外/因此”等模板化连接词，改用事实与论证关系自然衔接。");
  if (uniformityScore >= 6 || burstinessScore >= 2.5) suggestions.push("调整句长节奏，穿插短句与长句，避免连续使用结构相近的长句。");
  if (evidenceRelief + verifiableRelief < 8) suggestions.push("补充本研究的具体实验条件、数据、样本量、图表编号或文献引用，让论证更有据可查。");
  if (signals[6].score >= 5) suggestions.push("把“一方面……另一方面”“不仅……更是”等工整对举改为直接陈述。");
  if (lexicalScore >= 2.0) suggestions.push("替换重复出现的抽象词与套话，用更具体的对象、动作和结果组织句子。");
  if (paragraphUniformityScore >= 2.0) suggestions.push("按论证需要调整段落长短，避免每段字数与结构过于接近。");
  if (!suggestions.length) suggestions.push("整体表达较自然，可继续核对论证细节和引用规范。");

  let summary;
  if (score >= 65) summary = "文本中存在较密集的模板化表达或句长高度均匀等特征，建议逐段复核并补充具体研究细节。";
  else if (score >= 35) summary = "文本存在一定模板化或均匀化特征，建议结合具体数据与个性化表述进行润色。";
  else summary = "未发现明显的模板化聚集特征；该结果仅为风格启发式参考。";

  return {
    provider: "local_heuristic",
    providerLabel: "本地可解释启发式预检",
    engineVersion: AIGC_ENGINE_VERSION,
    score, band, bandLabel, summary, signals,
    highRiskParagraphs: highParagraphs,
    highRiskParagraphCount: paragraphResults.length,
    metrics: {
      engineVersion: AIGC_ENGINE_VERSION,
      wordCount, paragraphCount: paraCount, sentenceCount: sents.length,
      avgSentenceLength: round(avgLen, 1),
      sentenceLengthCV: round(cv, 3),
      burstiness: round(burstiness, 3),
      longSentenceRatio: round(longSentenceRatio, 3),
      lexicalDiversity: lexicalDiversity !== null ? round(lexicalDiversity, 3) : null,
      paragraphLengthCV: paragraphLengthCV !== null ? round(paragraphLengthCV, 3) : null,
      connectorCount,
      connectorDensityPer100: round(connectorDensity, 2),
      figureTableRefs: figureTableHits,
      citationMarkers: citationMarkerHits,
      templateHits,
      evidenceHits,
      templateLabels: templateLabels.slice(0, 8),
      suggestedActionCount: highParagraphs.length,
      paragraphDensity: round(paragraphDensity, 2),
    },
    suggestions,
    disclaimers: [
      "AI 疑似率由本地可解释文本特征估算，仅作为提交前自查参考，不等同于任何第三方 AIGC 检测结论。",
      "我们不会承诺“保证通过检测”或“保证降低 AI 率”，请对论文内容与引用真实性负责。",
    ],
  };
}

export const band = bandOf;
export default detectHeuristic;
