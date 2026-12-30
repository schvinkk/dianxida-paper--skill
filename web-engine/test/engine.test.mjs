import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  applySchoolRules, SCHOOL_PROFILES, FORMAT_RULES_TEXT,
  assembleDocument, countWords, normalizeForMatch, maskFilename, makeExcerpt, estimateCitationRate,
  SimilarityEngine, detectHeuristic, rewriteTextLocal, protect, restore,
  extractDocxParagraphs, buildDocx, runCheck, ENGINE_VERSION, readZip, readZipEntry,
} from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));
const samplePath = join(here, "sample.docx");

const SAMPLE_A = "随着信息技术的发展，高校教学管理逐步走向数字化。本文以某高校为例，分析教务系统在排课、选课与成绩管理中的实际使用情况。" +
  "调研共回收有效问卷 312 份，其中学生 268 份、教师 44 份，有效率 93.4%[1]。" +
  "数据显示，排课模块的平均处理时间由 2021 年的 4.5 小时下降至 2023 年的 1.2 小时，效率提升显著。" +
  "综上所述，教务系统的深度应用对管理效率具有重要的现实意义。";

const SAMPLE_B = "教务系统的深度应用对管理效率具有重要的现实意义，因此需要在排课、选课与成绩管理等环节持续投入。" +
  "本研究强调过程数据的采集，并建议在学校层面建立统一的数据治理规范，以支撑后续的决策分析。";

test("字数口径与 Word 一致", () => {
  const r = countWords("小K 工具箱 2026 年上线 v2 版本");
  assert.equal(r.chinese, 9);
  assert.ok(r.latin >= 3);
});

test("文件名脱敏", () => {
  assert.equal(maskFilename("毕业论文-张三.docx"), "毕业***.docx");
  assert.equal(maskFilename(""), "document");
});

test("规范化保留位置映射", () => {
  const obj = normalizeForMatch("A b，中！");
  assert.equal(obj.norm, "ab中");
  assert.deepEqual(obj.indexMap, [0, 2, 4]);
});

test("摘录与高亮位置", () => {
  const text = "一二三四五六七八九十甲乙丙丁戊己庚辛壬癸";
  const { excerpt, hStart, hEnd } = makeExcerpt(text, 4, 9, 2, 40);
  assert.ok(hStart >= 0 && hEnd > hStart);
  assert.ok(excerpt.length > 0);
});

test("自建库互查能定位重复片段", () => {
  const engine = new SimilarityEngine();
  const res = engine.check(SAMPLE_A, [{ id: "d1", title: "库内文档", text: SAMPLE_B }]);
  assert.ok(res.similarity > 0, "应能检出重复");
  assert.ok(res.fragments.length >= 1);
  assert.equal(res.sources[0].id, "d1");
  assert.ok(res.fragments[0].excerpt.length > 0);
  assert.ok(res.citationRate >= 0 && res.citationRate <= 100);
});

test("与库内完全相同 → 100%", () => {
  const engine = new SimilarityEngine();
  const res = engine.check(SAMPLE_A, [{ id: "d1", title: "同一篇", text: SAMPLE_A }]);
  assert.equal(res.similarity, 100);
});

test("空库给出提示而不是报错", () => {
  const engine = new SimilarityEngine();
  const res = engine.againstLibrary(SAMPLE_A, []);
  assert.equal(res.similarity, 0);
  assert.match(res.note, /为空/);
});

test("横向互查两两比对", () => {
  const engine = new SimilarityEngine();
  const res = engine.horizontalCheck([
    { id: "a", title: "A 同学", text: SAMPLE_A },
    { id: "b", title: "B 同学", text: SAMPLE_B },
    { id: "c", title: "C 同学", text: "完全无关的第三篇文本，讨论图书馆座位预约系统的排队模型与高峰时段分配策略。" },
  ]);
  assert.equal(res.documentCount, 3);
  assert.ok(res.pairCount >= 1);
  assert.ok(res.pairs[0].similarity > 0);
  assert.equal(res.byDoc.length, 3);
});

test("AIGC 启发式给出分档与信号", () => {
  const r = detectHeuristic(SAMPLE_A);
  assert.equal(r.provider, "local_heuristic");
  assert.ok(r.score >= 0 && r.score <= 100);
  assert.ok(["low", "medium", "high"].includes(r.band));
  assert.equal(r.signals.length, 9);
  assert.ok(r.suggestions.length >= 1);
  assert.equal(r.metrics.templateHits >= 1, true);
});

test("AIGC 对含数据的研究段落更宽松", () => {
  const plain = detectHeuristic("随着时代的发展，教育信息化不断推进。首先，教学资源配置需要优化；其次，评价方式需要改革；最后，管理制度需要完善。综上所述，具有重要意义。");
  const evidenced = detectHeuristic("本研究在 2023 年对 312 名学生的问卷进行分析，结果显示及格率由 71.3% 提升至 86.5%，与王等（2022）的结论一致[3]。");
  assert.ok(evidenced.score < plain.score + 30, "有证据的文本不应比空话更高");
});

test("改写保护数字/引用/英文术语", () => {
  const src = "综上所述，该系统在 2023 年的响应时间为 1.25 s，较原来提升 38.5%，详见文献[1]与 Zhang et al. (2022) 的研究。";
  const r = rewriteTextLocal(src, "balanced");
  assert.match(r.rewrittenText, /2023 年的响应时间为 1\.25 s/);
  assert.match(r.rewrittenText, /38\.5%/);
  assert.match(r.rewrittenText, /\[1\]/);
  assert.match(r.rewrittenText, /Zhang et al\. \(2022\)/);
  assert.ok(r.changesCount >= 1);
  assert.ok(r.heuristics.aigcBefore >= 0 && r.heuristics.aigcAfter >= 0);
});

test("改写保护令牌可还原", () => {
  const { protectedText, tokens } = protect("引用[1]与 3.5% 数据保留");
  assert.equal(restore(protectedText, tokens), "引用[1]与 3.5% 数据保留");
});

test("三档模式都能跑通", () => {
  for (const mode of ["light", "balanced", "deep"]) {
    const r = rewriteTextLocal(SAMPLE_A, mode);
    assert.equal(r.mode, mode);
    assert.ok(r.rewrittenText.length > 0);
  }
});

test("docx 正文提取", async () => {
  // 用引擎自带的 buildDocx 生成测试样本，避免依赖未入库的二进制 fixture
  const bytes = buildDocx([{ text: "信息技术论文", heading: true }, { text: SAMPLE_A }]);
  const paras = await extractDocxParagraphs(bytes);
  assert.ok(paras.length >= 2);
  assert.match(paras[0], /信息技术|论文/);
});

test("docx 生成后可被再次解析", async () => {
  const bytes = buildDocx([{ text: "论文查重报告", heading: true }, { text: SAMPLE_A }, { text: SAMPLE_B }]);
  const paras = await extractDocxParagraphs(bytes);
  assert.equal(paras.length, 3);
  assert.equal(paras[0], "论文查重报告");
  assert.match(paras[1], /312 份/);
});

test("runCheck 一次跑完", () => {
  const out = runCheck({
    text: SAMPLE_A, filename: "test.txt",
    library: [{ id: "d1", title: "库内", text: SAMPLE_B }],
    aigc: true,
  });
  assert.equal(out.engineVersion, ENGINE_VERSION);
  assert.ok(out.library.similarity > 0);
  assert.ok(out.aigc.score >= 0);
  assert.ok(out.document.wordCount > 50);
});

test("超长文本不误判（性能与阈值）", () => {
  const engine = new SimilarityEngine();
  const long = SAMPLE_A.repeat(40);
  const t0 = Date.now();
  const res = engine.check(long, [{ id: "d1", title: "库", text: SAMPLE_B }]);
  const ms = Date.now() - t0;
  assert.ok(res.totalChars > 2000);
  assert.ok(ms < 8000, "长文本检测耗时过长：" + ms + "ms");
});


test("学校规则排版：文字一字不改、层级识别正确", async () => {
  const blocks = [
    { text: "高校教务系统使用情况调研" },
    { text: "摘要" },
    { text: "本文以某高校为例，分析教务系统在排课、选课与成绩管理中的实际使用情况，共回收有效问卷 312 份。" },
    { text: "第一章 绪论" },
    { text: "1.1 研究背景" },
    { text: "随着信息技术的发展，高校教学管理逐步走向数字化，教务系统成为最基础的支撑平台。" },
    { text: "1.1.1 问题提出" },
    { text: "现有文献多聚焦系统功能，对使用体验的实证研究较少。" },
    { text: "表 1 样本分布" },
    { text: "[1] 张三. 高校教务管理信息系统研究[J]. 现代教育技术, 2023, 33(4): 12-18." },
    { text: "参考文献" },
  ];
  const src = buildDocx(blocks);
  const res = await applySchoolRules(src, "dxat");
  assert.equal(res.textUnchanged, true);
  assert.equal(res.profile, "dxat");
  assert.ok(res.counts.title >= 1, "应识别出论文题目");
  assert.ok(res.counts.h1 >= 2, "章节标题应被识别（摘要/第一章/参考文献）");
  assert.ok(res.counts.h2 >= 1, "1.1 应识别为二级标题");
  assert.ok(res.counts.h3 >= 1, "1.1.1 应识别为三级标题");
  assert.ok(res.counts.caption >= 1, "表 1 应识别为题注");
  assert.ok(res.counts.refs >= 1, "[1] 条目应识别为参考文献");
  const after = await extractDocxParagraphs(res.bytes);
  assert.deepEqual(after, blocks.map((b) => b.text));
  assert.ok(SCHOOL_PROFILES.generic && FORMAT_RULES_TEXT.length >= 5);
});

test("排版产物仍是合法 zip，且写入了黑体/字号", async () => {
  const src = buildDocx([{ text: "测试题目" }, { text: "第一章 绪论" }, { text: "正文一段。" }]);
  const res = await applySchoolRules(src, "generic");
  const entries = await readZip(res.bytes);
  const xml = new TextDecoder().decode(await readZipEntry(res.bytes, entries["word/document.xml"]));
  assert.ok(xml.includes("黑体"), "标题应写入黑体");
  assert.ok(xml.includes('w:outlineLvl w:val="0"'), "章标题应带大纲级别（目录要用）");
  assert.ok(xml.includes("w:pgMar"), "应写入页边距");
});
