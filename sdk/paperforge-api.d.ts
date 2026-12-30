/**
 * PaperForge 论文工坊 JavaScript SDK 类型声明（v1.1+）
 * 与 sdk/paperforge-api.js 的 UMD 导出保持一致：
 *   - 浏览器：<script src="paperforge-api.js"></script> → window.PaperForge
 *   - ESM/打包器：import { PaperForgeClient } from './paperforge-api.js'
 *   - CommonJS：const { PaperForgeClient } = require('./paperforge-api.js')
 */

export type ReportFormat = 'html' | 'md' | 'pdf' | 'docx' | 'json';
export type PayMethod = 'wechat' | 'alipay';
export type LibraryScope = 'class' | 'department' | 'group' | 'other';
export type LibraryRole = 'owner' | 'admin' | 'member';
export type RewriteMode = 'light' | 'balanced' | 'deep';
export type CheckType = 'paperpass' | 'academic' | 'private' | 'aigc';

export interface PaperForgeClientOptions {
  /** 服务地址，默认 ''（同源部署）。示例：https://paper.example.com */
  baseUrl?: string;
  /** 已有访问令牌（可选），登录/注册成功后自动更新 */
  token?: string;
  /** 自定义 fetch 实现（测试、Node 代理场景） */
  fetchImpl?: typeof fetch;
  /** 额外请求头 */
  headers?: Record<string, string>;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  query?: Record<string, string | number | boolean | undefined | null> | null;
  json?: unknown;
  form?: FormData;
  auth?: boolean;
  raw?: boolean;
  fallbackFilename?: string;
  headers?: Record<string, string>;
}

/** 二进制下载结果：blob + 服务端 Content-Disposition 解析出的文件名 */
export interface BinaryResponse {
  blob: Blob;
  filename: string;
  headers: Headers;
  [key: string]: unknown;
}

/** Word 改写结果：在 BinaryResponse 基础上附带统计报告 */
export interface RewriteDocxResponse extends BinaryResponse {
  report: Record<string, unknown> | null;
}

export interface AuthUser {
  id: number;
  email: string;
  name: string;
  role: string;
  [key: string]: unknown;
}

export interface AuthResponse {
  token: string;
  user: AuthUser;
  [key: string]: unknown;
}

export interface PreflightDimension {
  key: 'structure' | 'citations' | 'writing' | 'compliance' | string;
  label: string;
  score: number;
  max: number;
  summary: string;
}

export interface PreflightAction {
  priority: number;
  severity: 'high' | 'medium' | 'low' | string;
  title: string;
  detail: string;
  ctaLabel: string;
  ctaHref: string;
}

export interface PreflightReport {
  engineVersion: string;
  generatedAt: string;
  file: { name: string; format: string; wordCount: number; charCount: number; paragraphCount: number; pageCount: number | null; titleHint: string };
  score: number;
  grade: string;
  summary: string;
  dimensions: PreflightDimension[];
  structure: {
    score: number; max: number; presentCount: number; expectedCount: number; headingCount: number;
    sections: Array<{ key: string; label: string; required: boolean; found: boolean; heading: string; chars: number }>;
    missing: Array<{ key: string; label: string; required: boolean; hint: string }>;
    outline: Array<{ level: number; title: string; wordCount: number }>;
  };
  citations: Record<string, any>;
  writing: Record<string, any>;
  compliance: Record<string, any>;
  actions: PreflightAction[];
  disclaimer: string;
  markdown: string;
  [key: string]: any;
}

export type ReferenceFormat = 'json' | 'md' | 'docx';

export interface ReferenceEntry {
  index: number;
  number: number;
  originalNumber: number | null;
  authors: string;
  title: string;
  typeCode: string;
  typeLabel: string;
  typeMarker: string;
  typeInferred: boolean;
  year: string;
  source: string;
  volume: string;
  issue: string;
  pages: string;
  doi: string;
  url: string;
  raw: string;
  normalized: string;
  duplicateOf?: number;
  issues: Array<{ severity: string; code: string; message: string }>;
  [key: string]: unknown;
}

export interface ReferencesReport {
  engineVersion: string;
  generatedAt: string;
  stats: {
    total: number; normalizedCount: number; typeInferredCount: number;
    missingYearCount: number; missingAuthorCount: number; missingTitleCount: number;
    missingSourceCount: number; duplicateCount: number; issueCount: number; autoFixedCount: number;
  };
  entries: ReferenceEntry[];
  duplicates: Array<{ index: number; duplicateOf: number; preview: string }>;
  issues: Array<{ severity: string; code: string; message: string; sample?: string }>;
  formattedText: string;
  markdown: string;
  disclaimer: string;
  source?: { mode: string; fileName: string; format: string };
  [key: string]: any;
}

export interface UploadCheckOptions {
  checkTypes?: CheckType[] | string;
  libraryId?: number | string;
  addToLibrary?: boolean;
  fileName?: string;
}

export interface UploadCheckResponse {
  taskId: string;
  orderNo: string | null;
  estimatedPrice: number;
  estimatedPriceCents: number;
  quote: Record<string, unknown>;
  wordCount: number;
  charCount: number;
  maskedFileName: string;
  checkTypes: string[];
  requiresPayment: boolean;
  order: Record<string, unknown> | null;
  [key: string]: unknown;
}

export interface WaitForReportOptions {
  intervalMs?: number;
  timeoutMs?: number;
  onProgress?: ((payload: Record<string, unknown>, status: string) => void) | null;
}

export interface FormatDocxOptions {
  profileId?: string;
  profile?: Record<string, unknown> | null;
  metadata?: Record<string, string>;
  options?: Record<string, unknown>;
  dryRun?: boolean;
  fileName?: string;
}

export interface LibraryCreateInput {
  name: string;
  description?: string;
  scope?: LibraryScope | string;
}

export interface PaperForgeErrorInit {
  status?: number;
  code?: string;
  detail?: string;
  payload?: unknown;
  url?: string;
}

/** 统一的 API 错误对象；status/code 便于业务分支处理 */
export class PaperForgeError extends Error {
  status?: number;
  code?: string;
  detail?: string;
  payload?: unknown;
  url?: string;
  constructor(message: string, init?: PaperForgeErrorInit);
}

export class PaperForgeClient {
  baseUrl: string;
  token: string;
  fetchImpl: typeof fetch;
  extraHeaders: Record<string, string>;

  constructor(options?: PaperForgeClientOptions);

  isLoggedIn(): boolean;
  setToken(token: string): void;
  request(methodOrPath: string, pathOrOptions?: string | RequestOptions, opts?: RequestOptions): Promise<any>;
  get(path: string, query?: RequestOptions['query'], opts?: RequestOptions): Promise<any>;
  post(path: string, json?: unknown, opts?: RequestOptions): Promise<any>;
  put(path: string, json?: unknown, opts?: RequestOptions): Promise<any>;
  patch(path: string, json?: unknown, opts?: RequestOptions): Promise<any>;
  del(path: string, opts?: RequestOptions): Promise<any>;

  // 公共与认证
  health(): Promise<Record<string, unknown>>;
  privacyPolicy(): Promise<Record<string, unknown>>;
  pricing(): Promise<Record<string, unknown>>;
  register(input: { email: string; password: string; name?: string }): Promise<AuthResponse>;
  login(input: { email: string; password: string }): Promise<AuthResponse>;
  logout(): void;
  me(): Promise<AuthUser | { user: AuthUser }>;

  // 免费论文体检（公开接口）
  preflight(file: Blob, options?: { fileName?: string }): Promise<PreflightReport>;
  preflightReportMarkdown(file: Blob, options?: { fileName?: string }): Promise<BinaryResponse>;
  preflightReportDocx(file: Blob, options?: { fileName?: string }): Promise<BinaryResponse>;

  // 参考文献工坊（公开接口，仅内存）
  formatReferences(text: string, options?: { format?: 'json' }): Promise<ReferencesReport>;
  formatReferences(text: string, options: { format: 'md' | 'docx' }): Promise<BinaryResponse>;
  referencesFromFile(file: Blob, options?: { format?: 'json'; fileName?: string }): Promise<ReferencesReport>;
  referencesFromFile(file: Blob, options: { format: 'md' | 'docx'; fileName?: string }): Promise<BinaryResponse>;

  // 查重检测
  uploadCheck(file: Blob, options?: UploadCheckOptions): Promise<UploadCheckResponse>;
  createCheck(file: Blob, options?: UploadCheckOptions): Promise<UploadCheckResponse>;
  payCheckOrder(taskId: string, payMethod?: PayMethod | string): Promise<Record<string, unknown>>;
  getReport(taskId: string): Promise<Record<string, unknown>>;
  downloadReport(taskId: string, format?: ReportFormat): Promise<BinaryResponse>;
  deleteTask(taskId: string): Promise<Record<string, unknown>>;
  listTasks(query?: { limit?: number; status?: string }): Promise<Record<string, unknown>>;
  listOrders(query?: { limit?: number }): Promise<Record<string, unknown>>;
  getOrder(orderNo: string): Promise<Record<string, unknown>>;
  payOrder(orderNo: string, payMethod?: PayMethod | string): Promise<Record<string, unknown>>;
  mockPay(orderNo: string): Promise<Record<string, unknown>>;
  waitForReport(taskId: string, options?: WaitForReportOptions): Promise<Record<string, unknown>>;

  // 辅助改写
  rewriteText(input: { text: string; mode?: RewriteMode; orderNo?: string }): Promise<Record<string, unknown>>;
  rewriteDocx(file: Blob, options?: { mode?: RewriteMode; orderNo?: string; fileName?: string }): Promise<RewriteDocxResponse>;

  // 学校规则排版
  listProfiles(): Promise<Record<string, unknown>>;
  parseRequirement(file: Blob, fileName?: string): Promise<Record<string, unknown>>;
  formatDocx(file: Blob, options?: FormatDocxOptions): Promise<BinaryResponse>;
  formatDryRun(file: Blob, options?: FormatDocxOptions): Promise<Record<string, unknown>>;

  // 自建库
  listLibraries(): Promise<Record<string, unknown>>;
  createLibrary(input: LibraryCreateInput): Promise<Record<string, unknown>>;
  getLibrary(libraryId: number | string): Promise<Record<string, unknown>>;
  updateLibrary(libraryId: number | string, patch: Record<string, unknown>): Promise<Record<string, unknown>>;
  deleteLibrary(libraryId: number | string): Promise<Record<string, unknown>>;
  importDocument(libraryId: number | string, file: Blob, fileName?: string): Promise<Record<string, unknown>>;
  deleteDocument(libraryId: number | string, documentId: number | string): Promise<Record<string, unknown>>;
  listMembers(libraryId: number | string): Promise<Record<string, unknown>>;
  addMember(libraryId: number | string, input: { email: string; role?: LibraryRole | string }): Promise<Record<string, unknown>>;
  removeMember(libraryId: number | string, memberUserId: number | string): Promise<Record<string, unknown>>;
  batchCheck(
    libraryId: number | string,
    files: Blob[],
    options?: { mode?: 'vertical' | 'horizontal'; addToLibrary?: boolean },
  ): Promise<Record<string, unknown>>;
  buyPackage(libraryId: number | string): Promise<Record<string, unknown>>;

  // 投诉 / 反馈
  createComplaint(input: { content: string; orderNo?: string; contact?: string }): Promise<Record<string, unknown>>;

  // 管理后台
  adminStats(): Promise<Record<string, unknown>>;
  adminGetPricing(): Promise<Record<string, unknown>>;
  adminUpdatePricing(payload: Record<string, unknown>): Promise<Record<string, unknown>>;
  adminListOrders(query?: Record<string, unknown>): Promise<Record<string, unknown>>;
  adminRefundOrder(orderNo: string, input: { amountCents?: number; reason?: string }): Promise<Record<string, unknown>>;
  adminListTasks(query?: Record<string, unknown>): Promise<Record<string, unknown>>;
  adminRetryTask(taskId: string): Promise<Record<string, unknown>>;
  adminListProfiles(): Promise<Record<string, unknown>>;
  adminCreateProfile(input: {
    name: string;
    school?: string;
    description?: string;
    isPublic?: boolean;
    profile?: Record<string, unknown> | null;
    requirementFile?: Blob | null;
  }): Promise<Record<string, unknown>>;
  adminUpdateProfile(
    profileId: number | string,
    input: { name: string; school?: string; description?: string; isPublic?: boolean; profile: Record<string, unknown> },
  ): Promise<Record<string, unknown>>;
  adminDeleteProfile(profileId: number | string): Promise<Record<string, unknown>>;
  adminGetUpstream(): Promise<Record<string, unknown>>;
  adminUpdateUpstream(payload: Record<string, unknown>): Promise<Record<string, unknown>>;
  adminTestUpstream(): Promise<Record<string, unknown>>;
  adminGetPrivacy(): Promise<Record<string, unknown>>;
  adminUpdatePrivacy(input: { textTtlSeconds: number; reportRetentionDays: number; allowUserAddToLibrary: boolean }): Promise<Record<string, unknown>>;
  adminPurgePrivacy(): Promise<Record<string, unknown>>;
  adminListLibraries(): Promise<Record<string, unknown>>;
  adminListUsers(limit?: number): Promise<Record<string, unknown>>;
  adminListComplaints(query?: Record<string, unknown>): Promise<Record<string, unknown>>;
  adminUpdateComplaint(complaintId: number | string, status?: string): Promise<Record<string, unknown>>;
  adminListAudit(limit?: number): Promise<Record<string, unknown>>;
}

export function appendForm(form: FormData, data: Record<string, unknown>): FormData;
export function saveBlob(blob: Blob, filename?: string): void;
export const VERSION: string;

declare const PaperForge: {
  VERSION: string;
  PaperForgeClient: typeof PaperForgeClient;
  PaperForgeError: typeof PaperForgeError;
  appendForm: typeof appendForm;
  saveBlob: typeof saveBlob;
};
export default PaperForge;