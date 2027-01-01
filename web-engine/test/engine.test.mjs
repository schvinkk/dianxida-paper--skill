import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  applySchoolRules, SCHOOL_PROFILES, FORMAT_RULES_TEXT, preflightText,
  assembleDocument, countWords, normalizeForMatch, maskFilename, makeExcerpt, estimateCitationRate,
  SimilarityEngine, LibraryIndex, simhash64, hamming64, citationSpans, detectHeuristic, rewriteTextLocal, protect, restore,
  extractDocxParagraphs, buildDocx, runCheck, mergeReport, renderReportMarkdown, ENGINE_VERSION, readZip, readZipEntry,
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
  const bytes = new Uint8Array(readFileSync(samplePath));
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


test("论文体检：缺章/悬空引用/占位符能被指出", () => {
  const text = `示例题目
第一章 绪论
本研究讨论高校教务管理信息化问题，引用文献[1]。
结果与分析
数据显示效率提升[3]，此处待补充具体数据。
参考文献
[1] 张三. 高校教务管理信息系统研究[J]. 现代教育技术, 2023.
[2] 李四. 教育信息化概论[M]. 北京: 高等教育出版社, 2021.
`;
  const r = preflightText(text);
  assert.equal(r.engineVersion, "preflight-2.0-web");
  assert.ok(r.score >= 0 && r.score <= 100);
  assert.equal(r.dimensions.length, 4);
  const codes = [...r.structure.issues, ...r.citations.issues, ...r.compliance.issues].map((x) => x.code);
  assert.ok(codes.includes("placeholder"), "应发现占位符");
  assert.ok(codes.includes("cited_but_missing"), "应发现正文引用 [3] 没有对应条目");
  assert.ok(codes.includes("reference_not_cited"), "应发现 [2] 未被引用");
  assert.ok(r.structure.missing.some((m) => m.key === "abstract"), "应提示缺摘要");
  assert.ok(r.actions.length > 0);
});

test("论文体检：文档齐全时分数明显更高", () => {
  const good = `调研题目
摘要
本文以某高校为例，分析教务系统在排课、选课与成绩管理中的实际使用情况，共回收有效问卷 312 份，有效率 93.4%。结果显示排课效率提升明显，成绩管理模块使用率偏低，需要针对性优化。
关键词
教务系统；高校；排课；问卷
绪论
教务管理信息化是高校数字化的基础环节，本文关注其真实使用体验。
文献综述
已有研究多聚焦功能清单，缺少使用体验层面的实证证据[1]。
研究方法
采用问卷调查与访谈相结合的方式，样本来自三所高校的在读学生与教务人员。
结果与分析
排课模块的平均处理时间由 2021 年的 4.5 小时下降至 2023 年的 1.2 小时[1]，与文献[2]的结论一致。
讨论
结果说明流程再造比单纯上线系统更关键，这与已有观察相符。
结论
教务系统的深度应用对管理效率有提升，但需要配套培训与制度约束。
参考文献
[1] 张三. 高校教务管理信息系统研究[J]. 现代教育技术, 2023, 33(4): 12-18.
[2] 李四. 教育信息化概论[M]. 北京: 高等教育出版社, 2021.
`;
  const r = preflightText(good);
  assert.ok(r.score >= 80, "齐全文档应得高分，实际 " + r.score);
  assert.ok(r.structure.presentCount >= 7);
});


test("SimHash：近重复距离小、不相关距离大", () => {
  const a = "本研究以高校教务系统为对象，采用问卷调查与访谈相结合的方式，回收有效问卷三百一十二份。";
  const b = "本研究以高校教务系统为对象，采用问卷调查与访谈相结合的方式，回收有效问卷312份。";
  const c = "完全无关的另一段文字，讲的是气候变暖对海洋生态与极地冰川的系统性影响。";
  const ha = simhash64(a);
  assert.ok(hamming64(ha, simhash64(b)) < 16, "近似文本应小于 16");
  assert.ok(hamming64(ha, simhash64(c)) > 20, "无关文本应大于 20");
});

test("SimHash 粗筛：库大时跳过明显不同的文档，且不漏掉相似文档", () => {
  const engine = new SimilarityEngine();
  // 正文要 ≥200 字才会触发粗筛（短文本走逐字比对更准）
  const query = ("本研究以高校教务系统为对象，采用问卷调查与访谈相结合的方式，对三所高校的教务人员与在校学生开展调研，"
    + "共发放问卷三百五十份，回收有效问卷三百一十二份，有效回收率为百分之八十九点一。"
    + "结果显示排课模块的平均处理時間由二〇二一年的四点五小时下降至二〇二三年的一点二小时，"
    + "成绩管理模块的使用率仅为百分之四十七，明显低于排课与选课模块。"
    + "访谈资料进一步说明，成绩管理模块的操作路径较长、权限设置复杂，是使用率偏低的主要原因。").repeat(1);
  const sources = [];
  for (let i = 0; i < 40; i++) {
    sources.push({
      id: "far" + i, title: "无关" + i,
      text: ("气候变暖对海洋生态的影响研究，涉及极地冰川、洋流变化与渔业资源的重新分布；"
        + "该研究以近三十年卫星观测数据为基础，分析表层温度、盐度与浮游生物量的长期趋势，编号" + i + "。").repeat(2),
    });
  }
  sources.push({ id: "near", title: "相似", text: query });
  // 粗筛是显式开启的（默认逐字比对更准）
  const plain = engine.check(query, sources);
  assert.equal(plain.prefilter.used, false, "默认不开粗筛");
  assert.ok(plain.similarity > 80, "默认也能识别相似文档");

  const r = engine.check(query, sources, { prefilter: true, maxHamming: 20 });
  assert.ok(r.prefilter.used, "显式开启后应该启用粗筛");
  assert.ok(r.prefilter.skipped > 0, "应该跳过部分无关文档");
  assert.ok(r.similarity > 80, "相似文档仍应被识别，实际 " + r.similarity);
  assert.equal(r.sources[0].id, "near");
});

test("关掉粗筛结果一致", () => {
  const engine = new SimilarityEngine();
  const query = "本研究以高校教务系统为对象，采用问卷调查与访谈相结合的方式，回收有效问卷三百一十二份。";
  const sources = [{ id: "s1", text: query }];
  const a = engine.check(query, sources);
  const b = engine.check(query, sources, { noPrefilter: true });
  assert.equal(a.similarity, b.similarity);
});


test("引用感知：引号内容与带 [n] 的句子不算重复", () => {
  const engine = new SimilarityEngine();
  const src = [{ id: "s1", title: "库内", text: "本研究以高校教务系统为对象，采用问卷调查与访谈相结合的方式，回收有效问卷三百一十二份。" }];
  const plain = "本研究以高校教务系统为对象，采用问卷调查与访谈相结合的方式，回收有效问卷三百一十二份。";
  const cited = "正如已有研究所述，“" + plain + "”[1]。";
  const spans = citationSpans(cited);
  assert.ok(spans.length >= 1, "应识别出引用区间");
  const a = engine.check(plain, src);
  const b = engine.check(cited, src);
  assert.ok(a.similarity > 80, "纯重复应高分");
  assert.ok(b.similarity > 0, "引用文本仍会命中指纹");
  assert.ok(b.quota && b.quota.exemptChars > 0, "应统计豁免字数");
  assert.ok(b.quota.similarityExcludingQuotes < b.similarity, "扣除引用后应更低");
});

test("段落级对齐：能指出第几段与库内文档相似", () => {
  const engine = new SimilarityEngine();
  const sources = [
    { id: "s1", title: "往届论文A", text: "排课模块的平均处理时间由四点五小时下降至一点二小时，效率提升显著。" },
    { id: "s2", title: "往届论文B", text: "成绩管理模块的使用率偏低，主要原因是操作路径较长、权限设置复杂。" },
  ];
  const paras = [
    "本文研究高校教务系统的实际使用情况，采用问卷与访谈相结合的混合方法开展调研工作。",
    "排课模块的平均处理时间由四点五小时下降至一点二小时，效率提升显著。",
    "成绩管理模块的使用率偏低，主要原因是操作路径较长、权限设置复杂。",
  ];
  const rows = engine.alignParagraphs(paras, sources, { minChars: 20 });
  assert.ok(rows.length >= 2, "应至少对齐两段");
  const byIdx = Object.fromEntries(rows.map((r) => [r.paragraphIndex, r]));
  assert.ok(byIdx[1] && byIdx[1].sourceId === "s1" && byIdx[1].similarity > 80, "第 2 段应对上 s1");
  assert.ok(byIdx[2] && byIdx[2].sourceId === "s2" && byIdx[2].similarity > 80, "第 3 段应对上 s2");
});


test("改写：重复连接词只换第二处，且不动数字与引用", () => {
  const t = "因此，样本共 312 份。因此，结论具有参考价值[1]。因此，仍需扩大样本。";
  const r = rewriteTextLocal(t, "balanced");
  assert.ok(r.rewrittenText.includes("312"), "数字不能被改");
  assert.ok(r.rewrittenText.includes("[1]"), "引用标注不能被改");
  const first = r.rewrittenText.indexOf("因此");
  const second = r.rewrittenText.indexOf("因此", first + 2);
  assert.ok(second < 0 || r.rewrittenText.indexOf("据此") >= 0, "第二处应换成同义连接词");
  assert.ok(r.changes.some((c) => c.type === "connective" || c.reason.includes("重复使用")), "应有连接词替换记录");
});

test("改写：新增学术套话规则生效（light 模式至少一处）", () => {
  const r = rewriteTextLocal("综上所述，该方案具有一定的参考价值，取得了良好的效果。", "light");
  assert.ok(r.changesCount > 0, "应至少有 1 处改动");
  assert.ok(!/综上所述/.test(r.rewrittenText), "套话应被替换");
});


test("合并报告：一次跑出重复率 + 规范分 + 段落对齐", () => {
  const text = "论文题目\n本文以某高校教务系统为对象，采用问卷与访谈相结合的混合方法，回收有效问卷三百一十二份。\n"
    + "采用问卷调查与访谈相结合的方式，样本来自三所高校，覆盖教务人员与在校学生。\n"
    + "排课模块的平均处理时间由四点五小时下降至一点二小时，效率提升较为明显。";
  const lib = [{ id: "s1", title: "往届论文A", text: "采用问卷调查与访谈相结合的方式，样本来自三所高校，覆盖教务人员与在校学生。" }];
  const r = runCheck({ text, library: lib, preflight: true });
  assert.ok(r.merged, "应该生成 merged 总览");
  assert.ok(typeof r.merged.similarity === "number", "应带重复率");
  assert.ok(typeof r.merged.score === "number", "应带规范分");
  assert.ok(r.merged.headline.includes("重复率") && r.merged.headline.includes("规范"), "headline 应同时包含两项");
  assert.ok(Array.isArray(r.merged.paragraphs) && r.merged.paragraphs.length >= 1, "应带段落对齐");
  assert.ok(Array.isArray(r.merged.issues), "应带合并问题清单");
});

test("合并报告：不传 preflight 时行为不变", () => {
  const r = runCheck({ text: "一段普通文本，用于确认默认行为没有被改动。" });
  assert.equal(r.merged, undefined);
  assert.ok(r.document && r.document.charCount > 0);
});


test("库索引：200 篇里只取少量候选，且不漏掉真正相似的那篇", () => {
  const mk = (i) => ("第" + i + "节 研究设计：气候变暖对海洋生态与极地冰川、洋流变化的影响，以卫星观测数据为基础，"
    + "分析表层温度、盐度与浮游生物量的长期趋势，样本覆盖十二个海域。").repeat(2);
  const docs = [];
  for (let i = 0; i < 200; i++) docs.push({ id: "d" + i, title: "文" + i, text: mk(i) });
  const near = ("本研究以高校教务系统为对象，采用问卷与访谈相结合的方式，对三所高校开展调研，回收有效问卷三百一十二份，"
    + "结果显示排课模块效率显著提升，成绩管理模块使用率偏低。").repeat(2);
  docs.push({ id: "near", title: "相关文档", text: near });

  const idx = new LibraryIndex(docs);
  assert.equal(idx.size, 201);
  const cands = idx.candidates(near);
  assert.ok(cands.length < 20, "候选应远少于全库，实际 " + cands.length);
  assert.ok(cands.some((d) => d.id === "near"), "不能漏掉真正相似的文档");

  const withIndex = new SimilarityEngine().check(near, docs, { index: idx });
  const without = new SimilarityEngine().check(near, docs);
  assert.equal(withIndex.similarity, without.similarity, "带索引与全量结果应一致");
  assert.ok(withIndex.sources.some((s) => s.id === "near"));
});

test("库索引：查询过短时回退全量，不会漏检", () => {
  const docs = [
    { id: "a", title: "A", text: "排课模块的平均处理时间由四点五小时下降至一点二小时。" },
    { id: "b", title: "B", text: "成绩管理模块使用率偏低，原因是操作路径较长。" },
  ];
  const idx = new LibraryIndex(docs);
  const r = new SimilarityEngine().check("排课模块的平均处理时间由四点五小时下降至一点二小时。", docs, { index: idx });
  assert.ok(r.similarity > 80, "短查询也应该命中最相似文档，实际 " + r.similarity);
});


test("Markdown 报告：包含重复率、引用豁免、段落对齐与体检建议", () => {
  const text = "论文题目\n摘要\n本文以某高校教务系统为对象，采用问卷与访谈相结合的混合方法，回收有效问卷三百一十二份。\n"
    + "关键词\n教务系统；高校\n绪论\n教务管理信息化是高校数字化的基础环节[1]。\n"
    + "研究方法\n采用问卷调查与访谈相结合的方式，样本来自三所高校，覆盖教务人员与在校学生。\n"
    + "结果与分析\n排课模块的平均处理时间由四点五小时下降至一点二小时。\n结论\n系统成熟度仍需提升。\n"
    + "参考文献\n[1] 张三. 高校教务管理信息系统研究[J]. 现代教育技术, 2023.";
  const lib = [{ id: "s1", title: "往届论文A", text: "采用问卷调查与访谈相结合的方式，样本来自三所高校，覆盖教务人员与在校学生。" }];
  const r = runCheck({ text, library: lib, preflight: true });
  const md = renderReportMarkdown(r, { title: "测试报告" });
  assert.ok(md.includes("# 测试报告"));
  assert.ok(md.includes("重复率"));
  assert.ok(md.includes("规范性体检"));
  assert.ok(md.includes("段落对齐") || md.includes("来源"), "应有来源或段落对齐表");
  assert.ok(md.includes("——") === false);
});
