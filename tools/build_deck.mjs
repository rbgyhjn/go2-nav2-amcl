import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

const WORKSPACE = path.resolve(".");
const RUNTIME_NODE_MODULES =
  "C:/Users/ThinkPad/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules";
const RUNTIME_PYTHON =
  "C:/Users/ThinkPad/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe";
const SKILL_DIR =
  "C:/Users/ThinkPad/.codex/plugins/cache/openai-primary-runtime/presentations/26.1215.10338/skills/presentations";
const STAGING_DIR = path.join(WORKSPACE, ".output-build", "deck");
const RENDER_DIR = path.join(STAGING_DIR, "renders");
const FINAL_PPTX = path.join(WORKSPACE, "output", "AIOS_PPT_draft_v0.1.pptx");
const CANDIDATE_PPTX = path.join(STAGING_DIR, "AIOS_PPT_draft_v0.1_candidate.pptx");
const RECEIPT_PATH = path.join(STAGING_DIR, "AIOS_PPT_draft_v0.1.validation.json");
process.env.RUNTIME_NODE_MODULES = RUNTIME_NODE_MODULES;

const {
  Presentation,
  PresentationFile,
} = await import(
  pathToFileURL(
    path.join(RUNTIME_NODE_MODULES, "@oai/artifact-tool", "dist", "artifact_tool.mjs"),
  ).href
);
const {
  makeNativeBulletParagraphs,
  makeSpeakerNotesParagraphs,
} = await import(
  pathToFileURL(
    path.join(SKILL_DIR, "container_tools", "artifact_tool_utils.mjs"),
  ).href
);
const { finalizePresentation } = await import(
  pathToFileURL(
    path.join(SKILL_DIR, "container_tools", "artifact_tool_utils.mjs"),
  ).href
);

await fs.mkdir(STAGING_DIR, { recursive: true });
await fs.mkdir(RENDER_DIR, { recursive: true });
await fs.mkdir(path.dirname(FINAL_PPTX), { recursive: true });

const FONT = "Microsoft YaHei";
const C = {
  ink: "#18231F",
  forest: "#145C47",
  forestDeep: "#0F3F32",
  forestSoft: "#E8F0EB",
  coral: "#C85A32",
  coralSoft: "#F7EAE3",
  amber: "#B7791F",
  amberSoft: "#FBF1D9",
  red: "#AA382E",
  redSoft: "#F8E7E4",
  paper: "#FBFCfa",
  white: "#FFFFFF",
  muted: "#5B6963",
  line: "#D2DDD7",
  inkSoft: "#34433D",
  blue: "#315E73",
  blueSoft: "#E8F0F4",
};

const presentation = Presentation.create({
  slideSize: { width: 1280, height: 720 },
});

function rect(slide, {
  name,
  x,
  y,
  w,
  h,
  fill = C.white,
  line = C.line,
  radius = 6,
  geometry = "roundRect",
}) {
  return slide.shapes.add({
    name,
    geometry,
    position: { left: x, top: y, width: w, height: h },
    fill,
    line: line ? { style: "solid", fill: line, width: 1 } : { style: "solid", fill: "none", width: 0 },
    borderRadius: radius,
  });
}

function line(slide, { name, x, y, w, h = 0, color = C.line, width = 1 }) {
  return slide.shapes.add({
    name,
    geometry: "line",
    position: { left: x, top: y, width: w, height: h },
    fill: "none",
    line: { style: "solid", fill: color, width },
  });
}

function text(slide, {
  name,
  value,
  x,
  y,
  w,
  h,
  size = "17pt",
  color = C.ink,
  bold = false,
  italic = false,
  align = "left",
  valign = "top",
  insets = 0,
  lineSpacing = 1.14,
  placeholderType,
  wrap = "square",
  autoFit = "none",
}) {
  const shape = slide.shapes.add({
    name,
    geometry: "textbox",
    position: { left: x, top: y, width: w, height: h },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
    placeholderType,
  });
  shape.text = value;
  shape.text.style = {
    typeface: FONT,
    fontSize: size,
    color,
    bold,
    italic,
    alignment: align,
    verticalAlignment: valign,
    insets,
    lineSpacing,
    wrap,
    autoFit,
  };
  return shape;
}

function bullets(slide, {
  name,
  items,
  x,
  y,
  w,
  h,
  size = "17pt",
  color = C.ink,
  spaceAfterPoints = 8,
  lineSpacing = 1.15,
}) {
  const shape = slide.shapes.add({
    name,
    geometry: "textbox",
    position: { left: x, top: y, width: w, height: h },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  shape.text = makeNativeBulletParagraphs(items, {
    marginLeftPoints: 20,
    hangingPoints: 10,
    spaceAfterPoints,
    bulletCharacter: "•",
  });
  shape.text.style = {
    typeface: FONT,
    fontSize: size,
    color,
    lineSpacing,
    alignment: "left",
    verticalAlignment: "top",
    insets: 0,
    autoFit: "none",
  };
  return shape;
}

function styleCell(cell, {
  value,
  fill,
  color = C.ink,
  bold = false,
  size = "13pt",
  align = "left",
}) {
  cell.value = value;
  cell.fill = fill;
  cell.text.style = {
    typeface: FONT,
    fontSize: size,
    color,
    bold,
    alignment: align,
    verticalAlignment: "middle",
    insets: { top: 7, right: 9, bottom: 7, left: 9 },
    lineSpacing: 1.05,
    autoFit: "none",
  };
}

function table(slide, {
  name,
  x,
  y,
  w,
  h,
  widths,
  values,
  headerFill = C.forest,
  bodyFills = [C.white, C.forestSoft],
  headerColor = C.white,
  size = "13pt",
  headerSize = "12.5pt",
  aligns = [],
}) {
  const shape = slide.tables.add({
    rows: values.length,
    columns: values[0].length,
    left: x,
    top: y,
    width: w,
    height: h,
    columnWidths: widths,
    values,
  });
  shape.borders.assign({ style: "solid", fill: C.line, width: 1 });
  for (let r = 0; r < values.length; r += 1) {
    for (let c = 0; c < values[r].length; c += 1) {
      const cell = shape.getCell(r, c);
      styleCell(cell, {
        value: values[r][c],
        fill: r === 0 ? headerFill : bodyFills[(r - 1) % bodyFills.length],
        color: r === 0 ? headerColor : C.ink,
        bold: r === 0 || c === 0,
        size: r === 0 ? headerSize : size,
        align: r === 0 ? "left" : (aligns[c] ?? "left"),
      });
    }
  }
  return shape;
}

function addSlideNumber(slide, number) {
  text(slide, {
    name: "Page number",
    value: String(number).padStart(2, "0"),
    x: 1172,
    y: 676,
    w: 44,
    h: 22,
    size: "10.5pt",
    color: C.forest,
    bold: true,
    align: "right",
  });
}

function bodySlide({
  number,
  kicker,
  title,
  subtitle,
  notes,
  background = C.paper,
}) {
  const slide = presentation.slides.add();
  slide.background.fill = background;
  text(slide, {
    name: "Section kicker",
    value: kicker,
    x: 64,
    y: 30,
    w: 520,
    h: 24,
    size: "11pt",
    color: C.coral,
    bold: true,
    lineSpacing: 1,
  });
  text(slide, {
    name: "Title",
    value: title,
    x: 64,
    y: 58,
    w: 1130,
    h: 54,
    size: "29pt",
    color: C.forestDeep,
    bold: true,
    placeholderType: "title",
    lineSpacing: 1,
    autoFit: "none",
  });
  text(slide, {
    name: "Subtitle",
    value: subtitle,
    x: 64,
    y: 119,
    w: 1090,
    h: 36,
    size: "14.5pt",
    color: C.muted,
    placeholderType: "subtitle",
    lineSpacing: 1.12,
  });
  rect(slide, {
    name: "Header accent",
    geometry: "rect",
    x: 64,
    y: 158,
    w: 54,
    h: 4,
    fill: C.coral,
    line: null,
    radius: 0,
  });
  line(slide, {
    name: "Footer divider",
    x: 64,
    y: 668,
    w: 1152,
    color: C.line,
    width: 1,
  });
  text(slide, {
    name: "Footer label",
    value: "2026 操作系统设计赛 · proj4 · 待实测审阅稿",
    x: 64,
    y: 676,
    w: 700,
    h: 22,
    size: "10.5pt",
    color: C.muted,
    lineSpacing: 1,
  });
  addSlideNumber(slide, number);
  slide.speakerNotes.text = makeSpeakerNotesParagraphs(notes);
  return slide;
}

function topStat(slide, { name, x, y, w, label, value, color = C.forest }) {
  rect(slide, {
    name: `${name} band`,
    geometry: "rect",
    x,
    y,
    w,
    h: 86,
    fill: C.white,
    line: C.line,
    radius: 4,
  });
  rect(slide, {
    name: `${name} marker`,
    geometry: "rect",
    x,
    y,
    w: 5,
    h: 86,
    fill: color,
    line: null,
    radius: 0,
  });
  text(slide, {
    name: `${name} value`,
    value,
    x: x + 18,
    y: y + 13,
    w: w - 30,
    h: 30,
    size: "20pt",
    color,
    bold: true,
    lineSpacing: 1,
  });
  text(slide, {
    name: `${name} label`,
    value: label,
    x: x + 18,
    y: y + 47,
    w: w - 30,
    h: 28,
    size: "11.5pt",
    color: C.muted,
    lineSpacing: 1.05,
  });
}

function arrowLabel(slide, { name, x, y, value = "→", size = "24pt", color = C.coral }) {
  text(slide, {
    name,
    value,
    x,
    y,
    w: 44,
    h: 38,
    size,
    color,
    bold: true,
    align: "center",
    valign: "middle",
    lineSpacing: 1,
  });
}

// 01 — Cover and upstream relationship
{
  const slide = presentation.slides.add();
  slide.background.fill = C.forestDeep;
  rect(slide, {
    name: "Cover left rail",
    geometry: "rect",
    x: 56,
    y: 0,
    w: 8,
    h: 720,
    fill: C.coral,
    line: null,
    radius: 0,
  });
  text(slide, {
    name: "Cover kicker",
    value: "2026 操作系统设计赛 · 功能挑战赛道 · proj4",
    x: 88,
    y: 58,
    w: 760,
    h: 30,
    size: "13pt",
    color: "#F1C5AE",
    bold: true,
    lineSpacing: 1,
  });
  text(slide, {
    name: "Title",
    value: "Go2 导航载荷的\n边缘 AIOS 资源管控层",
    x: 88,
    y: 126,
    w: 700,
    h: 176,
    size: "39pt",
    color: C.white,
    bold: true,
    placeholderType: "title",
    lineSpacing: 1.12,
  });
  text(slide, {
    name: "Subtitle",
    value: "系统层负责隔离、调度、监测与恢复，导航作为真实验证负载",
    x: 90,
    y: 315,
    w: 690,
    h: 64,
    size: "18pt",
    color: "#D7E8E0",
    placeholderType: "subtitle",
    lineSpacing: 1.2,
  });
  rect(slide, {
    name: "Status band",
    geometry: "rect",
    x: 90,
    y: 410,
    w: 375,
    h: 42,
    fill: "#163F35",
    line: null,
    radius: 4,
  });
  text(slide, {
    name: "Status text",
    value: "已合入 fork · 离线测试通过 · 真机待验证",
    x: 107,
    y: 418,
    w: 342,
    h: 25,
    size: "12.5pt",
    color: "#F7D9CA",
    bold: true,
    lineSpacing: 1,
  });

  // Native editable hierarchy motif on the right
  rect(slide, {
    name: "Core lane",
    x: 832,
    y: 124,
    w: 348,
    h: 116,
    fill: "#1C5141",
    line: "#4C8A76",
    radius: 6,
  });
  text(slide, {
    name: "Core lane label",
    value: "CORE",
    x: 856,
    y: 144,
    w: 90,
    h: 24,
    size: "11pt",
    color: "#9ED3BF",
    bold: true,
    lineSpacing: 1,
  });
  text(slide, {
    name: "Core lane copy",
    value: "AMCL · 控制器 · 短驱动路径",
    x: 856,
    y: 176,
    w: 278,
    h: 32,
    size: "17pt",
    color: C.white,
    bold: true,
    lineSpacing: 1,
  });
  rect(slide, {
    name: "Essential lane",
    x: 808,
    y: 260,
    w: 372,
    h: 116,
    fill: "none",
    line: "#6A9385",
    radius: 6,
  });
  text(slide, {
    name: "Essential lane label",
    value: "ESSENTIAL",
    x: 832,
    y: 280,
    w: 120,
    h: 24,
    size: "11pt",
    color: "#9ED3BF",
    bold: true,
    lineSpacing: 1,
  });
  text(slide, {
    name: "Essential lane copy",
    value: "全局规划 · 行为树 · 代价地图",
    x: 832,
    y: 312,
    w: 300,
    h: 32,
    size: "17pt",
    color: C.white,
    lineSpacing: 1,
  });
  rect(slide, {
    name: "Opportunistic lane",
    x: 784,
    y: 396,
    w: 396,
    h: 116,
    fill: "none",
    line: "#66877C",
    radius: 6,
  });
  text(slide, {
    name: "Opportunistic lane label",
    value: "OPPORTUNISTIC",
    x: 808,
    y: 416,
    w: 150,
    h: 24,
    size: "11pt",
    color: "#9ED3BF",
    bold: true,
    lineSpacing: 1,
  });
  text(slide, {
    name: "Opportunistic lane copy",
    value: "RViz · 日志 · 地图保存 · 回放",
    x: 808,
    y: 448,
    w: 326,
    h: 32,
    size: "17pt",
    color: C.white,
    lineSpacing: 1,
  });

  // Upstream chain
  line(slide, { name: "Chain rule", x: 88, y: 580, w: 1104, color: "#426B5D", width: 1 });
  const chainY = 610;
  rect(slide, {
    name: "Upstream source box",
    x: 88,
    y: chainY,
    w: 285,
    h: 66,
    fill: "#153B31",
    line: "#4C7567",
    radius: 5,
  });
  text(slide, { name: "Upstream source label", value: "FishPlusDragon", x: 106, y: 620, w: 238, h: 22, size: "14pt", color: C.white, bold: true, lineSpacing: 1 });
  text(slide, { name: "Upstream source role", value: "驱动 · 感知 · SLAM 基础", x: 106, y: 646, w: 238, h: 20, size: "10.5pt", color: "#B9D2C9", lineSpacing: 1 });
  arrowLabel(slide, { name: "Arrow 1", x: 385, y: 624 });
  rect(slide, {
    name: "Current project box",
    x: 442,
    y: chainY,
    w: 330,
    h: 66,
    fill: "#153B31",
    line: "#4C7567",
    radius: 5,
  });
  text(slide, { name: "Current project label", value: "go2-nav2-amcl", x: 460, y: 620, w: 285, h: 22, size: "14pt", color: C.white, bold: true, lineSpacing: 1 });
  text(slide, { name: "Current project role", value: "Nav2 / AMCL 集成与真机闭环记录", x: 460, y: 646, w: 285, h: 20, size: "10.5pt", color: "#B9D2C9", lineSpacing: 1 });
  arrowLabel(slide, { name: "Arrow 2", x: 781, y: 624, color: "#F1C5AE" });
  rect(slide, {
    name: "Contribution box",
    x: 838,
    y: chainY,
    w: 354,
    h: 66,
    fill: "#2F3329",
    line: "#8E8261",
    radius: 5,
  });
  text(slide, { name: "Contribution label", value: "本队 system_layer", x: 856, y: 620, w: 310, h: 22, size: "14pt", color: "#FFE1D2", bold: true, lineSpacing: 1 });
  text(slide, { name: "Contribution role", value: "cgroup · 调度 · 探针 · 可逆降级", x: 856, y: 646, w: 310, h: 20, size: "10.5pt", color: "#E7D4C8", lineSpacing: 1 });

  slide.speakerNotes.text = makeSpeakerNotesParagraphs({
    cues: [
      "用一句话说明定位：已有导航只是真实负载，本次拟申请的增量位于 Linux 与 ROS 2 之间的资源管控层。",
      "强调第三块仍为候选骨架，不能把目标机制讲成已通过真机验证的成果。",
    ],
    sources: [
      "项目定位与上游关系：docs/01_增量边界与AI披露.md；provenance/FILE_DIFF_EVIDENCE.md。",
    ],
  });
}

// 02 — Current facts and delivery boundary
{
  const slide = bodySlide({
    number: 2,
    kicker: "01 / 事实边界",
    title: "先把已实现、待实现与待实测分开",
    subtitle: "审计基线的差异证明导航集成，fork 首批 8 个提交承载系统层候选实现与材料",
    notes: {
      cues: [
        "说明审计基线只有 1 次提交，本 fork 首批已新增 8 个主题提交，初赛提交数量门槛已满足。",
        "明确系统层候选骨架已合入，但还没有真机数据，且决赛前仍需在初赛基线后新增至少 4 次真实提交。",
      ],
      sources: ["核验依据：provenance/FILE_DIFF_EVIDENCE.md；docs/08_证据与待办核验.md。"],
    },
  });
  topStat(slide, { name: "facts", x: 64, y: 184, w: 270, label: "fork 总提交数（含审计基线）", value: "9+ 次", color: C.forest });
  topStat(slide, { name: "upstream", x: 354, y: 184, w: 270, label: "与上游逐字节一致的 src 文件", value: "173 / 176", color: C.forest });
  topStat(slide, { name: "delta", x: 644, y: 184, w: 270, label: "同名修改的源码文件", value: "3 个", color: C.amber });
  topStat(slide, { name: "system", x: 934, y: 184, w: 282, label: "真机调度与延迟实验结果", value: "0 项", color: C.red });

  rect(slide, { name: "Fact panel", x: 64, y: 302, w: 552, h: 324, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Fact panel heading", value: "fork 中可复核的内容", x: 88, y: 326, w: 480, h: 28, size: "17pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  bullets(slide, {
    name: "Fact bullets",
    items: [
      "首批 8 个提交覆盖系统层、实验、文档与导出材料",
      "cgroup、调度、探针与降级骨架已入库，35 项离线测试通过",
      "原有 3 个改动文件、参数与地图仍归导航集成",
      "真机闭环为书面记录，尚缺日志、视频与时间戳",
    ],
    x: 88,
    y: 370,
    w: 496,
    h: 230,
    size: "15pt",
    spaceAfterPoints: 10,
  });

  rect(slide, { name: "Gap panel", x: 648, y: 302, w: 568, h: 324, fill: C.coralSoft, line: "#E3B8A6", radius: 6 });
  text(slide, { name: "Gap panel heading", value: "必须在正式提交前关闭", x: 674, y: 326, w: 490, h: 28, size: "17pt", color: "#7D3A22", bold: true, lineSpacing: 1 });
  bullets(slide, {
    name: "Gap bullets",
    items: [
      "完成 Linux 目标机 cgroup、线程映射与调度验证",
      "补真机日志、视频、CSV 与文件 SHA-256",
      "决赛前在初赛基线后新增 ≥4 次真实提交",
      "补全 AI 交互记录并确认上游许可证状态",
    ],
    x: 674,
    y: 370,
    w: 510,
    h: 230,
    size: "15pt",
    spaceAfterPoints: 10,
  });
}

// 03 — Timing and executor problem
{
  const slide = bodySlide({
    number: 3,
    kicker: "02 / 问题定义",
    title: "单个长回调就能推迟核心链路",
    subtitle: "ROS 2 callback group 决定执行方式，但不会自动给出 Linux CPU 隔离、实时优先级或通信资源边界",
    notes: {
      cues: [
        "解释单线程 executor 的串行阻塞，以及多线程 executor 仍受 CFS、锁和 DDS 共核影响。",
        "本页是机制示意，不是实测时间线；实际抖动必须由实验 CSV 证明。",
      ],
      sources: ["代码事实：src/go2_navigation2/config/nav2_params.yaml；系统设计：docs/02_系统架构与冲突矩阵.md。"],
    },
  });

  rect(slide, { name: "Timeline frame", x: 64, y: 190, w: 742, h: 420, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Timeline heading", value: "单线程 executor 阻塞示意", x: 88, y: 212, w: 400, h: 28, size: "16pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  const lanes = [
    { label: "控制器定时回调", y: 266, color: C.forest, blocks: [{ x: 216, w: 112, label: "FollowPath" }, { x: 538, w: 92, label: "下一次" }], mark: "错过期望时刻" },
    { label: "全局规划 / 状态查询", y: 364, color: C.coral, blocks: [{ x: 306, w: 224, label: "长回调持续占用 executor" }], mark: "排队" },
    { label: "AMCL / TF 输出", y: 462, color: C.amber, blocks: [{ x: 216, w: 112, label: "更新" }, { x: 538, w: 92, label: "恢复" }], mark: "输出间隔拉长" },
  ];
  lanes.forEach((lane, i) => {
    text(slide, { name: `Lane ${i + 1} label`, value: lane.label, x: 88, y: lane.y + 8, w: 120, h: 42, size: "12.5pt", color: C.muted, bold: true, lineSpacing: 1.05 });
    rect(slide, { name: `Lane ${i + 1} rail`, geometry: "rect", x: 216, y: lane.y, w: 414, h: 54, fill: C.forestSoft, line: null, radius: 0 });
    lane.blocks.forEach((block, j) => {
      rect(slide, { name: `Lane ${i + 1} block ${j + 1}`, x: block.x, y: lane.y, w: block.w, h: 54, fill: lane.color, line: null, radius: 3 });
      text(slide, { name: `Lane ${i + 1} block ${j + 1} text`, value: block.label, x: block.x + 8, y: lane.y + 11, w: block.w - 16, h: 32, size: block.w > 120 ? "12.5pt" : "11.5pt", color: C.white, bold: true, align: "center", valign: "middle", lineSpacing: 1 });
    });
    line(slide, { name: `Lane ${i + 1} expected mark`, x: 310, y: lane.y - 8, w: 0, h: 70, color: C.coral, width: 2 });
    text(slide, { name: `Lane ${i + 1} note`, value: lane.mark, x: 648, y: lane.y + 10, w: 132, h: 34, size: "11.5pt", color: lane.color, bold: true, lineSpacing: 1 });
  });
  text(slide, { name: "Timeline disclaimer", value: "机制示意：横向长度不代表真实耗时，正式实验须使用同一时钟域与原始时间戳", x: 88, y: 560, w: 680, h: 22, size: "10.5pt", color: C.muted, italic: true, lineSpacing: 1 });

  rect(slide, { name: "Why panel", x: 838, y: 190, w: 378, h: 420, fill: C.forestDeep, line: null, radius: 6 });
  text(slide, { name: "Why panel heading", value: "为什么不能只调 ROS 参数", x: 866, y: 216, w: 320, h: 32, size: "18pt", color: C.white, bold: true, lineSpacing: 1 });
  bullets(slide, {
    name: "Why bullets",
    items: [
      "单线程 executor：长回调直接推迟短回调",
      "多线程 executor：仍需 Linux 分配 CPU 与线程策略",
      "整进程 FIFO：DDS 与服务线程可能一起抢占",
      "cgroup 硬限：可能诱发线程膨胀与重试",
    ],
    x: 866,
    y: 265,
    w: 320,
    h: 220,
    size: "13pt",
    color: C.white,
    spaceAfterPoints: 8,
  });
  rect(slide, { name: "Core rule", geometry: "rect", x: 866, y: 562, w: 320, h: 3, fill: C.coral, line: null, radius: 0 });
  text(slide, { name: "Core rule text", value: "先定位线程与任务，再谈优先级", x: 866, y: 575, w: 320, h: 22, size: "12pt", color: "#F1C5AE", bold: true, lineSpacing: 1 });
}

// 04 — Conflict matrix
{
  const slide = bodySlide({
    number: 4,
    kicker: "02 / 冲突矩阵",
    title: "四类干扰源尚未被当前项目量化",
    subtitle: "已确认的是频率配置与默认同机部署；真实争抢程度和系统层收益必须通过对照实验获得",
    notes: {
      cues: [
        "逐行解释三类任务对 CPU、内存、DDS 和可视化广播的风险。",
        "明确说目前写“待实测”的格子没有数据，不能称为当前表现。",
      ],
      sources: ["负载事实：src/go2_navigation2/config/nav2_params.yaml；矩阵来源：docs/02_系统架构与冲突矩阵.md。"],
    },
  });
  table(slide, {
    name: "Conflict matrix",
    x: 64,
    y: 188,
    w: 1152,
    h: 360,
    widths: [180, 243, 243, 243, 243],
    values: [
      ["任务类别", "CPU 争抢", "内存带宽 / 回收", "DDS 通信", "可视化广播"],
      ["核心实时链路", "控制器标称 15 Hz；与控制偏差待实测", "AMCL / 代价地图尾延迟机制待验证", "/amcl_pose、TF 与 /cmd_vel 到达间隔待实测", "RViz 订阅是否推迟核心发送线程：待测"],
      ["非核心但必需", "规划突发是否拖长路径响应：待实测", "全局代价地图内存增长与回收：待实测", "规划节点 DDS / TF 排队或重传：待实测", "大代价地图发布端的序列化与发送成本：待测"],
      ["可机会性执行", "RViz2 默认开启；峰值 CPU 与线程数待测", "渲染缓存、日志缓存对内存压力贡献待测", "订阅回放是否造成发送端队列增长：待测", "关闭或节流 RViz 能否改善核心指标：待测"],
    ],
    size: "12.5pt",
    headerSize: "12.5pt",
    bodyFills: [C.white, C.forestSoft],
  });
  rect(slide, { name: "Fact strip", x: 64, y: 574, w: 1152, h: 58, fill: C.amberSoft, line: "#E7C777", radius: 4 });
  text(slide, { name: "Fact strip label", value: "配置事实", x: 84, y: 588, w: 96, h: 26, size: "12pt", color: C.amber, bold: true, lineSpacing: 1 });
  text(slide, { name: "Fact strip copy", value: "局部代价地图 5 Hz 更新 / 2 Hz 发布 · 全局代价地图 1 Hz · 平滑器 20 Hz · AMCL 按运动阈值触发；这些都不是实测延迟", x: 180, y: 584, w: 1006, h: 32, size: "12pt", color: "#5B4318", lineSpacing: 1.1 });
}

// 05 — proj4 mapping
{
  const slide = bodySlide({
    number: 5,
    kicker: "03 / 赛题对应",
    title: "协同调度与硬件闭环可推进，推理项仍是缺口",
    subtitle: "本作品不会把 AMCL 粒子滤波称作 AI 推理；轻量推理必须单独部署模型并获得目标机数据",
    notes: {
      cues: [
        "强调资源与任务协同调度是当前主要抓手，硬件适配来自真实 Go2 闭环。",
        "轻量化推理没有实现，应在 PPT 与答辩中持续保持同一口径。",
      ],
      sources: ["赛题映射：docs/01_增量边界与AI披露.md；docs/05_技术方案书正文.md 第 6 节。"],
    },
  });
  table(slide, {
    name: "Proj4 mapping",
    x: 64,
    y: 190,
    w: 1152,
    h: 332,
    widths: [245, 435, 155, 317],
    values: [
      ["赛题关键词", "本作品对应目标机制", "当前状态", "证据 / 缺口"],
      ["资源与任务的协同调度", "cpuset 隔离、cpu.weight、显式 TID 策略、延迟探针、可逆降级", "候选骨架\n待真机验证", "system_layer/；35 项离线测试；四组对照待执行"],
      ["硬件适配", "Go2 驱动 / DDS / Nav2 闭环承载；系统层验证不破坏物理任务", "已有集成记录\n系统层待测", "上游来源说明；目标日志、视频、地图散列待归档"],
      ["轻量化推理引擎", "拟接入真实量化模型，报告精度、时延、内存与功耗", "未实现", "当前无模型；AMCL 不能替代推理；列为后续工作"],
    ],
    size: "13pt",
    headerSize: "12.5pt",
  });
  rect(slide, { name: "Gap callout", x: 64, y: 556, w: 1152, h: 78, fill: C.redSoft, line: "#D6A29B", radius: 4 });
  rect(slide, { name: "Gap callout marker", geometry: "rect", x: 64, y: 556, w: 6, h: 78, fill: C.red, line: null, radius: 0 });
  text(slide, { name: "Gap callout heading", value: "必须如实披露的最小缺口", x: 88, y: 570, w: 236, h: 26, size: "13pt", color: C.red, bold: true, lineSpacing: 1 });
  text(slide, { name: "Gap callout copy", value: "若官方要求三项均有可测实现，当前作品尚未满足轻量推理项；应先补真实模型，或核对是否可限定贡献范围后参赛。", x: 330, y: 568, w: 850, h: 42, size: "13pt", color: "#6E2F28", lineSpacing: 1.12 });
}

// 06 — Architecture
{
  const slide = bodySlide({
    number: 6,
    kicker: "04 / 系统架构",
    title: "资源管控层贯穿传感器到恢复闭环",
    subtitle: "每一层都保留可回读证据；线程、DDS、TF 与 executor 的归属必须一起核验",
    notes: {
      cues: [
        "从上到下讲五层：传感器、DDS/TF、cgroup/affinity、executor/配额、监控与恢复。",
        "右侧约束说明跨层问题不能被单个工具单独解决。",
      ],
      sources: ["架构来源：docs/02_系统架构与冲突矩阵.md；实现映射：system_layer/README.md。"],
    },
  });
  const layers = [
    { y: 188, label: "Go2 传感器与设备接口", body: "PointCloud2 · LaserScan · IMU · odom · Unitree API", color: C.forestDeep, text: C.white },
    { y: 270, label: "ROS 2 DDS 与 TF 数据流", body: "话题、QoS、线程归属、队列与过期策略", color: C.forest, text: C.white },
    { y: 352, label: "cgroup v2 + CPU affinity", body: "core / essential / opportunistic；CPU 核集合与权重", color: "#2C7660", text: C.white },
    { y: 434, label: "executor / callback group + 配额", body: "短回调与长回调分离；关键 TID 才尝试 SCHED_FIFO", color: C.forestSoft, text: C.ink },
    { y: 516, label: "监控与可逆降级", body: "latency_probe → 状态机 → cpu.weight 缩小 / 恢复", color: C.coralSoft, text: "#71331F" },
  ];
  layers.forEach((layer, index) => {
    rect(slide, { name: `Layer ${index + 1}`, x: 64, y: layer.y, w: 744, h: 66, fill: layer.color, line: index >= 3 ? C.line : null, radius: 5 });
    text(slide, { name: `Layer ${index + 1} label`, value: layer.label, x: 86, y: layer.y + 10, w: 340, h: 24, size: "15pt", color: layer.text, bold: true, lineSpacing: 1 });
    text(slide, { name: `Layer ${index + 1} body`, value: layer.body, x: 86, y: layer.y + 37, w: 680, h: 20, size: "11.5pt", color: layer.text, lineSpacing: 1 });
    if (index < layers.length - 1) {
      text(slide, {
        name: `Layer arrow ${index + 1}`,
        value: "↓",
        x: 420,
        y: layer.y + 66,
        w: 22,
        h: 16,
        size: "11.5pt",
        color: C.coral,
        bold: true,
        align: "center",
        valign: "middle",
        lineSpacing: 1,
      });
    }
  });
  rect(slide, { name: "Cross-layer panel", x: 842, y: 188, w: 374, h: 394, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Cross-layer heading", value: "跨层约束", x: 868, y: 212, w: 300, h: 30, size: "18pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  bullets(slide, {
    name: "Cross-layer bullets",
    items: [
      "cgroup 迁移整进程时，DDS 线程随之进入同一组",
      "AMCL / controller 主线程不一定是回调线程",
      "SCHED_FIFO 不解决用户态锁导致的反转",
      "cpu.max 前先节流 RViz / 日志数据流",
      "每次动作保存 cgroup、sched 与权重回读",
    ],
    x: 868,
    y: 260,
    w: 316,
    h: 280,
    size: "14pt",
    spaceAfterPoints: 12,
  });
  rect(slide, { name: "Recovery loop band", x: 64, y: 600, w: 1152, h: 42, fill: C.blueSoft, line: "#B9CDD7", radius: 4 });
  text(slide, { name: "Recovery loop text", value: "闭环边界：本轮先控制 opportunistic 权重；不停止 AMCL 或 /cmd_vel；阈值由 Baseline 标定", x: 84, y: 610, w: 1110, h: 24, size: "12.5pt", color: C.blue, bold: true, lineSpacing: 1 });
}

// 07 — cgroup hierarchy
{
  const slide = bodySlide({
    number: 7,
    kicker: "04 / cgroup 与调度",
    title: "让分层任务拥有可竞争的 CPU 资源",
    subtitle: "核心组独占 2 个逻辑 CPU；必需组与可机会组共享另外 6 个，使 cpu.weight 产生真实调控作用",
    notes: {
      cues: [
        "强调 4-5 与 0-3,6-7 是默认脚本假设，部署前必须用 lscpu 核验。",
        "首版不使用 cpu.max；若要使用硬配额，必须同时监测线程数和节流事件。",
      ],
      sources: ["脚本：system_layer/cgroup/setup_groups.sh；配置：system_layer/config/task_policy.json；架构：docs/02_系统架构与冲突矩阵.md。"],
    },
  });

  rect(slide, { name: "Tree panel", x: 64, y: 190, w: 420, h: 430, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Tree heading", value: "/sys/fs/cgroup/go2_aios", x: 88, y: 214, w: 370, h: 28, size: "15pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  const treeRows = [
    { y: 272, label: "core", detail: "cpuset 4-5 · weight 700", color: C.forest },
    { y: 366, label: "essential", detail: "cpuset 0-3,6-7 · weight 200", color: C.blue },
    { y: 460, label: "opportunistic", detail: "cpuset 0-3,6-7 · weight 100", color: C.coral },
  ];
  treeRows.forEach((row, i) => {
    rect(slide, { name: `Tree node ${i + 1}`, x: 110, y: row.y, w: 330, h: 66, fill: C.white, line: row.color, radius: 5 });
    rect(slide, { name: `Tree node ${i + 1} marker`, geometry: "rect", x: 110, y: row.y, w: 7, h: 66, fill: row.color, line: null, radius: 0 });
    text(slide, { name: `Tree node ${i + 1} label`, value: row.label, x: 132, y: row.y + 10, w: 260, h: 24, size: "16pt", color: row.color, bold: true, lineSpacing: 1 });
    text(slide, { name: `Tree node ${i + 1} detail`, value: row.detail, x: 132, y: row.y + 38, w: 275, h: 20, size: "11.5pt", color: C.muted, lineSpacing: 1 });
    line(slide, { name: `Tree stem ${i + 1}`, x: 86, y: row.y + 33, w: 24, color: row.color, width: 2 });
  });
  line(slide, { name: "Tree vertical", x: 86, y: 305, w: 0, h: 188, color: C.line, width: 2 });
  text(slide, { name: "Tree note", value: "cpuset 是分区，cpu.weight 只在共享 CPU 上竞争", x: 88, y: 562, w: 350, h: 34, size: "11.5pt", color: C.muted, italic: true, lineSpacing: 1.05 });

  table(slide, {
    name: "Scheduler strategy",
    x: 512,
    y: 190,
    w: 704,
    h: 278,
    widths: [170, 188, 178, 168],
    values: [
      ["任务类", "首版策略", "增强策略", "失败回退"],
      ["core", "cpuset + SCHED_OTHER", "核验后的回调 TID\nSCHED_FIFO 20 / 10", "SCHED_OTHER\nwarning + 日志"],
      ["essential", "cpuset + SCHED_OTHER", "保持 SCHED_OTHER", "不伪报隔离成功"],
      ["opportunistic", "cpuset + 最低权重", "权重减半；转发器节流", "恢复原权重"],
    ],
    size: "12pt",
    headerSize: "12pt",
  });
  rect(slide, { name: "Hard quota warning", x: 512, y: 492, w: 704, h: 128, fill: C.amberSoft, line: "#E7C777", radius: 5 });
  text(slide, { name: "Hard quota warning heading", value: "暂不使用 cpu.max", x: 538, y: 514, w: 220, h: 26, size: "15pt", color: C.amber, bold: true, lineSpacing: 1 });
  text(slide, { name: "Hard quota warning copy", value: "硬配额可能触发多线程进程新增线程或重试。若确需引入，必须同时节流数据流、设置 pids.max，并监测线程数、nr_throttled 与 P95 是否同步恶化。", x: 538, y: 551, w: 648, h: 46, size: "12pt", color: "#5B4318", lineSpacing: 1.12 });
}

// 08 — Experiment design
{
  const slide = bodySlide({
    number: 8,
    kicker: "05 / 实验设计",
    title: "四组逐级增加机制，先保证只改变一个变量",
    subtitle: "主实验施加固定非核心压力；同一地图、路线、初始位姿、参数、电量和 RViz 配置",
    notes: {
      cues: [
        "说明四组不是四个独立项目，而是逐级比较 cpuset、优先级与降级控制。",
        "时间不足时保留 Baseline 与仅隔离各 3 次，且不得运行未测组却写入结果。",
      ],
      sources: ["完整协议：docs/04_实验设计.md；空白模板：experiments/experiment_records_TEMPLATE.csv。"],
    },
  });
  table(slide, {
    name: "Experiment groups",
    x: 64,
    y: 190,
    w: 1152,
    h: 232,
    widths: [214, 268, 310, 360],
    values: [
      ["组别", "cgroup / affinity", "调度策略", "降级控制器"],
      ["Baseline", "不启用，默认全核", "SCHED_OTHER", "关闭"],
      ["仅隔离", "core 独占；另两组共享", "SCHED_OTHER；权重中性", "关闭"],
      ["隔离 + 优先级", "同上；逐 TID 核验", "仅安全回调尝试 SCHED_FIFO", "关闭"],
      ["完整方案", "同上", "同上", "开启：权重减半 + 恢复"],
    ],
    size: "13pt",
    bodyFills: [C.white, C.forestSoft],
  });
  const protocol = [
    { x: 64, label: "01  预热与稳定", value: "预热 5 min\nROS 栈稳定 2 min\n静置 30 s" },
    { x: 458, label: "02  同轮采集", value: "preflight / thread_map\n探针 + cpu.stat + 目标\n失败与接管保留" },
    { x: 852, label: "03  重复与归档", value: "每组 ≥3 次\n地图 / 参数 SHA-256\n原始 CSV 与环境快照" },
  ];
  protocol.forEach((item, i) => {
    rect(slide, { name: `Protocol ${i + 1}`, x: item.x, y: 458, w: 364, h: 162, fill: i === 2 ? C.coralSoft : C.white, line: i === 2 ? "#E3B8A6" : C.line, radius: 6 });
    text(slide, { name: `Protocol ${i + 1} heading`, value: item.label, x: item.x + 24, y: 480, w: 300, h: 28, size: "16pt", color: i === 2 ? "#7D3A22" : C.forestDeep, bold: true, lineSpacing: 1 });
    text(slide, { name: `Protocol ${i + 1} body`, value: item.value, x: item.x + 24, y: 524, w: 312, h: 72, size: "13pt", color: C.inkSoft, lineSpacing: 1.28 });
  });
}

// 09 — Results placeholder
{
  const slide = bodySlide({
    number: 9,
    kicker: "06 / 待实测结果",
    title: "在真实 CSV 生成前，结果页不绘制柱高",
    subtitle: "下表只定义最终展示字段；AMCL 输出年龄、相邻间隔与控制到达偏差不得混称回调计算耗时",
    notes: {
      cues: [
        "明确当前没有数值，所有单元格必须标待实测。",
        "解释三类延迟口径、三轮重复、失败保留和柱状图生成条件。",
      ],
      sources: ["指标定义：docs/04_实验设计.md M1-M9；模板：experiments/experiment_records_TEMPLATE.csv。"],
    },
  });
  table(slide, {
    name: "Results template",
    x: 64,
    y: 190,
    w: 690,
    h: 310,
    widths: [152, 134, 134, 138, 132],
    values: [
      ["组别", "AMCL 年龄\nP95 / ms", "AMCL 间隔\nP95 / ms", "控制偏差峰值\nms", "降级次数"],
      ["Baseline", "待实测", "待实测", "待实测", "0"],
      ["仅隔离", "待实测", "待实测", "待实测", "0"],
      ["隔离 + 优先级", "待实测", "待实测", "待实测", "0"],
      ["完整方案", "待实测", "待实测", "待实测", "待实测"],
    ],
    size: "12.5pt",
    headerSize: "11.5pt",
  });
  rect(slide, { name: "Chart placeholder", x: 786, y: 190, w: 430, h: 310, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Chart placeholder heading", value: "延迟对比柱状图", x: 812, y: 212, w: 280, h: 28, size: "16pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  text(slide, { name: "Chart placeholder unit", value: "P95 ms", x: 812, y: 246, w: 100, h: 20, size: "10.5pt", color: C.muted, bold: true, lineSpacing: 1 });
  line(slide, { name: "Chart y axis", x: 854, y: 280, w: 0, h: 154, color: C.inkSoft, width: 2 });
  line(slide, { name: "Chart x axis", x: 854, y: 434, w: 320, color: C.inkSoft, width: 2 });
  for (let i = 0; i < 4; i += 1) {
    text(slide, {
      name: `Chart x label ${i + 1}`,
      value: ["Base", "Iso", "Iso+RT", "Full"][i],
      x: 874 + i * 78,
      y: 444,
      w: 62,
      h: 20,
      size: "9.5pt",
      color: C.muted,
      align: "center",
      lineSpacing: 1,
    });
  }
  rect(slide, { name: "Chart empty state", x: 888, y: 302, w: 250, h: 78, fill: C.forestSoft, line: null, radius: 4 });
  text(slide, { name: "Chart empty state title", value: "等待真实 CSV", x: 908, y: 320, w: 210, h: 24, size: "14pt", color: C.forest, bold: true, align: "center", lineSpacing: 1 });
  text(slide, { name: "Chart empty state copy", value: "由原始数据生成柱高、散点与误差", x: 906, y: 351, w: 214, h: 18, size: "10pt", color: C.muted, align: "center", lineSpacing: 1 });
  rect(slide, { name: "Result rule", x: 64, y: 530, w: 1152, h: 112, fill: C.coralSoft, line: "#E3B8A6", radius: 4 });
  text(slide, { name: "Result rule heading", value: "最终句式", x: 88, y: 551, w: 118, h: 26, size: "13pt", color: "#7D3A22", bold: true, lineSpacing: 1 });
  text(slide, { name: "Result rule copy", value: "“在本次 3 次重复实验中，P95 从 X ms 变为 Y ms；三次结果分别为 a/b/c 与 d/e/f；样本数、原始文件与计算式随报告给出。”", x: 210, y: 546, w: 968, h: 44, size: "12.5pt", color: "#58352A", lineSpacing: 1.12 });
  text(slide, { name: "Result rule caution", value: "不写“大幅提升”“显著优于”；不从 3 次样本宣称统计显著性", x: 210, y: 602, w: 960, h: 22, size: "11pt", color: C.red, bold: true, lineSpacing: 1 });
}

// 10 — proj4 evidence map
{
  const slide = bodySlide({
    number: 10,
    kicker: "07 / 证据映射",
    title: "每项结论都应有文件、回读与实验证据",
    subtitle: "答辩时从赛题关键词跳到代码、回读日志或原始 CSV；当前缺口同样保留在表中",
    notes: {
      cues: [
        "逐项连接赛题关键词、状态和证据路径。",
        "不要越过证据强度：轻量推理未实现，协同调度待真机验证。",
      ],
      sources: ["映射来源：docs/01_增量边界与AI披露.md 第 2 节；docs/08_证据与待办核验.md。"],
    },
  });
  table(slide, {
    name: "Evidence map",
    x: 64,
    y: 190,
    w: 1152,
    h: 340,
    widths: [240, 320, 190, 402],
    values: [
      ["赛题关键词", "对应机制", "完成状态", "可出示证据"],
      ["资源与任务\n协同调度", "cgroup v2 分组、cpuset、cpu.weight、显式 TID FIFO、探针与可逆降级", "候选骨架\n真机待测", "system_layer/；35 项离线测试；阈值配置；待补四组 CSV"],
      ["硬件适配", "Go2 驱动、DDS、Nav2 / AMCL、物理目标闭环", "集成有记录\n调度层待证", "来源说明；目标日志、地图散列与视频待归档"],
      ["轻量化推理", "真实轻量模型的部署、量化、时延、内存与功耗", "未实现", "当前无模型文件与实验；不得以 AMCL 替代"],
    ],
    size: "13pt",
    headerSize: "12.5pt",
  });
  rect(slide, { name: "Evidence chain", x: 64, y: 558, w: 1152, h: 76, fill: C.blueSoft, line: "#B9CDD7", radius: 4 });
  text(slide, { name: "Evidence chain heading", value: "每条结论的证据链", x: 88, y: 575, w: 188, h: 26, size: "13pt", color: C.blue, bold: true, lineSpacing: 1 });
  text(slide, { name: "Evidence chain copy", value: "提交哈希 → 配置文件与脚本 → 环境快照 → PID/TID 与 cgroup 回读 → 原始 CSV → 汇总表 → PPT/视频时间戳", x: 282, y: 572, w: 890, h: 36, size: "13pt", color: "#294958", bold: true, lineSpacing: 1.13 });
}

// 11 — AI and upstream disclosure
{
  const slide = bodySlide({
    number: 11,
    kicker: "08 / 非本队来源与 AI 披露",
    title: "上游能力、队伍增量与 AI 使用分别披露",
    subtitle: "AI 输出只有经过人工修改、测试与目标平台验证后才进入完成状态",
    notes: {
      cues: [
        "先讲左上角的来源边界，再讲右侧 AI 披露表。",
        "说明前期 AI 工具与交互记录仍需队伍补齐，不能只保留 README 的概括表述。",
      ],
      sources: ["来源证据：provenance/THIRD_PARTY_NOTICES.md；AI 记录模板：provenance/AI_USE_LOG_TEMPLATE.md；声明草稿：docs/01_增量边界与AI披露.md。"],
    },
  });
  // Upstream strip
  rect(slide, { name: "Source strip", x: 64, y: 186, w: 1152, h: 78, fill: C.forestDeep, line: null, radius: 5 });
  text(slide, { name: "Source strip label", value: "非本队来源", x: 86, y: 204, w: 132, h: 28, size: "14pt", color: "#F1C5AE", bold: true, lineSpacing: 1 });
  text(slide, { name: "Source strip copy", value: "FishPlusDragon 上游 · 宇树 unitree_ros2 · ROS 2 Humble / Nav2 / slam_toolbox · Ubuntu 22.04 / Linux / Cyclone DDS · 内嵌 nlohmann/json 与 pointcloud_to_laserscan 第三方声明", x: 228, y: 198, w: 954, h: 44, size: "12.5pt", color: C.white, lineSpacing: 1.15 });

  rect(slide, { name: "Boundary panel", x: 64, y: 292, w: 390, h: 330, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Boundary heading", value: "增量边界", x: 88, y: 314, w: 290, h: 28, size: "17pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  bullets(slide, {
    name: "Boundary bullets",
    items: [
      "现有本队增量：Nav2 接入补全、参数、地图、文档",
      "驱动与模型等 173 个同名 src 文件归上游",
      "候选系统层：cgroup、策略、探针、降级",
      "许可证未确认前不自行补写统一根许可证",
    ],
    x: 88,
    y: 360,
    w: 338,
    h: 230,
    size: "13.5pt",
    spaceAfterPoints: 12,
  });

  table(slide, {
    name: "AI disclosure",
    x: 490,
    y: 292,
    w: 726,
    h: 330,
    widths: [165, 245, 316],
    values: [
      ["工具 / 版本", "使用环节", "人工修改与验证"],
      ["OpenAI Codex\n桌面端会话", "2026-12-16：边界梳理、代码骨架、实验方案与文档草稿", "逐项人工审阅；运行离线测试；目标机验证后再标完成；保存脱敏会话"],
      ["前期 AI 工具\n待从历史记录补全", "公开 README 所称的 Nav2 / AMCL 排查、参数与文档工作", "补录工具名、日期、提示摘要、人工改动和验证证据"],
    ],
    size: "12pt",
    headerSize: "12pt",
  });
  rect(slide, { name: "Disclosure note", x: 490, y: 630, w: 726, h: 22, fill: "none", line: null, radius: 0 });
  text(slide, { name: "Disclosure note text", value: "AI 披露必须同时出现在技术方案书、PPT 与脱敏交互记录中", x: 490, y: 630, w: 720, h: 20, size: "10.5pt", color: C.coral, bold: true, align: "right", lineSpacing: 1 });
}

// 12 — Limitations and roadmap
{
  const slide = bodySlide({
    number: 12,
    kicker: "09 / 局限与下一步",
    title: "先形成可复核的隔离证据，再扩展动态能力",
    subtitle: "当前方案是静态任务分类与有限闭环；多机、热功耗、推理与更长路线仍未覆盖",
    notes: {
      cues: [
        "坦诚说明当前静态分组、单平台、无推理模型与阈值未标定。",
        "路线先从 Baseline/仅隔离最小实验开始，再补 FIFO、降级和真实推理。",
      ],
      sources: ["局限与后续：docs/05_技术方案书正文.md 第 7 节；执行优先级：docs/08_证据与待办核验.md。"],
    },
  });
  rect(slide, { name: "Limits panel", x: 64, y: 190, w: 470, h: 430, fill: C.white, line: C.line, radius: 6 });
  text(slide, { name: "Limits heading", value: "当前边界", x: 90, y: 214, w: 270, h: 30, size: "18pt", color: C.forestDeep, bold: true, lineSpacing: 1 });
  bullets(slide, {
    name: "Limits bullets",
    items: [
      "任务分类与 CPU 分区仍为静态配置",
      "AMCL / controller 回调 TID 尚未插桩确认",
      "阈值 250 ms / 180 ms 是待标定初值",
      "未覆盖多机、长时间热漂移与真实功耗",
      "轻量推理与 RK3588 部署尚未实现",
    ],
    x: 90,
    y: 268,
    w: 414,
    h: 306,
    size: "14.5pt",
    spaceAfterPoints: 14,
  });

  const phases = [
    { y: 190, no: "P0", title: "可复核隔离", body: "完成目标机 cgroup、线程回读与 Baseline / 仅隔离各 3 次", color: C.forest, fill: C.forestSoft },
    { y: 342, no: "P1", title: "有限优先级与降级", body: "验证回调 TID 后再启用 FIFO；保存可逆动作与恢复窗口", color: C.blue, fill: C.blueSoft },
    { y: 494, no: "P2", title: "真实边缘推理", body: "接入轻量模型，报告精度、时延、内存、功耗与热约束", color: C.coral, fill: C.coralSoft },
  ];
  phases.forEach((phase, index) => {
    rect(slide, { name: `Phase ${index + 1}`, x: 578, y: phase.y, w: 638, h: 126, fill: phase.fill, line: index === 2 ? "#E3B8A6" : C.line, radius: 5 });
    text(slide, { name: `Phase ${index + 1} number`, value: phase.no, x: 604, y: phase.y + 24, w: 70, h: 36, size: "20pt", color: phase.color, bold: true, lineSpacing: 1 });
    text(slide, { name: `Phase ${index + 1} title`, value: phase.title, x: 682, y: phase.y + 20, w: 470, h: 30, size: "17pt", color: phase.color, bold: true, lineSpacing: 1 });
    text(slide, { name: `Phase ${index + 1} body`, value: phase.body, x: 682, y: phase.y + 57, w: 490, h: 44, size: "13pt", color: C.inkSoft, lineSpacing: 1.14 });
  });
  rect(slide, { name: "Stop rule", x: 578, y: 630, w: 638, h: 22, fill: "none", line: null, radius: 0 });
  text(slide, { name: "Stop rule text", value: "范围收敛：时间不足时保留真实隔离对照，不铺开未经验证的完整方案", x: 578, y: 628, w: 638, h: 24, size: "10.5pt", color: C.coral, bold: true, align: "right", lineSpacing: 1 });
}

// Render previews from the in-memory presentation.
for (const [index, slide] of presentation.slides.items.entries()) {
  const stem = `slide-${String(index + 1).padStart(2, "0")}`;
  const png = await presentation.export({ slide, format: "png", scale: 1 });
  await fs.writeFile(
    path.join(RENDER_DIR, `${stem}.png`),
    new Uint8Array(await png.arrayBuffer()),
  );
}

const exported = await PresentationFile.exportPptx(presentation);
await exported.save(CANDIDATE_PPTX);

const tableOwners = [4, 5, 8, 9, 10, 11];
const requirements = {
  explicitTotalSlideCount: 12,
  requiredNativeTableOwnerSlides: tableOwners,
  requiredNativeChartOwnerSlides: [],
  layoutArgs: [
    "--cover-role",
    "cover",
    "--expected-slide-size-emu",
    "12192000,6858000",
    "--validate-bullet-geometry",
    ...tableOwners.flatMap((number) => [
      "--require-native-table-slide",
      String(number),
    ]),
  ],
  fontPolicy: {
    basis: "design",
    families: [FONT],
    scriptFonts: { ea: FONT },
  },
};

const receipt = await finalizePresentation({
  ...requirements,
  workspaceDir: WORKSPACE,
  candidatePath: CANDIDATE_PPTX,
  finalPath: FINAL_PPTX,
  pythonExecutable: RUNTIME_PYTHON,
  integrityValidatorPath: path.join(
    SKILL_DIR,
    "container_tools",
    "inspect_presentation_package_integrity.py",
  ),
  layoutValidatorPath: path.join(
    SKILL_DIR,
    "container_tools",
    "inspect_presentation_layout_geometry.py",
  ),
  receiptPath: RECEIPT_PATH,
  verifyArtifactToolImport: true,
});

console.log(JSON.stringify({
  finalPath: receipt.finalPath,
  receiptPath: receipt.receiptPath,
  slideCount: presentation.slides.items.length,
}, null, 2));
