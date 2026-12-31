/**
 * 絮记 Xuji 文本记忆引擎 TypeScript SDK。
 *
 * 封装本地 xuji-http 服务的六动词 REST API，零运行时依赖
 * （用全局 fetch，Node >= 18 / 现代浏览器）。
 *
 * ```ts
 * import { XujiClient } from "xuji-memory";
 * const xuji = new XujiClient({ baseUrl: "http://127.0.0.1:8787" });
 * await xuji.record("lin", "user", "我生日是3月14日");
 * const r = await xuji.recall("lin", "我生日是哪天");
 * console.log(r.injection); // 拼进 system prompt
 * ```
 */

export type Layer = "core" | "active" | "ephemeral";

export interface XujiClientOptions {
  /** xuji-http 地址，默认 http://127.0.0.1:8787 */
  baseUrl?: string;
  /** 服务令牌（绑非回环时必填），经 Authorization: Bearer 发送 */
  token?: string;
  /** 单请求超时毫秒，默认 10000 */
  timeoutMs?: number;
  /** 自定义 fetch（测试/特殊运行时注入），默认全局 fetch */
  fetch?: typeof fetch;
}

export interface RecordReport {
  subject: string;
  /** 本轮新抽取入库条数（本地规则，零 Token） */
  extracted: number;
  total_entries: number;
  raw_messages: number;
}

export interface RecallLine {
  text: string;
  /** 本地估算 Token（预算裁剪口径，非 API 真实 usage） */
  est_tokens: number;
  kind: "anchor" | "relevant" | "notice" | "unresolved" | string;
}

export interface RecallReport {
  subject: string;
  /** 可直接拼进 system prompt 的注入文本；no_match 时首行是未找到声明 */
  injection: string;
  lines: RecallLine[];
  est_tokens: number;
  budget: number;
  summaries: string[];
  /**
   * 查询与注入的明确相关性：matched 有明确同话题内容；
   * no_match 记忆类问题但无明确相关内容（常驻背景不构成答案，
   * notice 非空）；unknown 指代含糊无法判定；
   * not_applicable 非记忆类输入。lines 长度永远不是命中证据。
   */
  /**
   * 标题/摘要命中路由回取的原文块（问具体细节以原文为准）；
   * 单独字段不占注入预算，宿主作易变段注入；未命中为 null/缺失。
   */
  recalled_originals?: {
    matched: string;
    kind: "summary" | "title" | string;
    keywords: string[];
    sources: { id: number; role: string; text: string }[];
    text: string;
  } | null;
  match_status: "matched" | "partial" | "no_match" | "unknown" | "not_applicable" | string;
  /** 被判定明确相关的注入行+摘要条数（非注入总条数） */
  matched_lines: number;
  /** no_match/partial 时的未找到声明，其余为 null */
  notice: string | null;
  /**
   * 未解决清单层：未闭环约定/计划/待办/提醒 + 未命中子问题
   * （kind=unanswered_query）。清单项不是已确认事实；
   * no_match/partial/unknown 时以 [未解决] 行注入。
   */
  unresolved: UnresolvedItem[];
}

export interface UnresolvedItem {
  text: string;
  kind: "commitment" | "plan" | "pending" | "reminder" | "unanswered_query" | string;
  source: "entry" | "raw" | "query" | string;
  entry_id?: string;
}

export interface SourceView {
  id: number;
  role: string;
  /** 来源原文；已被轮转清理时为空串 */
  text: string;
}

export interface EntryView {
  id: string;
  title: string;
  content: string;
  category: string;
  layer: string;
  importance: number;
  /** active / superseded（被新值替代）/ expired（临时状态衰减殆尽） */
  state: "active" | "superseded" | "expired" | string;
  src_ids: number[];
  /** 存储权重 w */
  weight: number;
  /** 当前衰减权重 0–1（注入评分口径） */
  decay_weight: number;
  /** 强化次数 k */
  reinforcements: number;
  /** 创建时间戳（秒） */
  created_at: number;
  /** 最近强化轮次 */
  last_turn: number;
  /** 来源原文列表 */
  sources: SourceView[];
}

export interface InspectReport {
  subject: string;
  entries: EntryView[];
  summaries: number;
  raw_messages: number;
}

export interface ExportPackage {
  format: "xuji-export";
  version: number;
  subject: string;
  [key: string]: unknown;
}

/** 服务端返回的错误（HTTP 非 2xx 或网络失败）。 */
export class XujiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "XujiError";
    this.status = status;
    this.code = code;
  }
}

export class XujiClient {
  private readonly baseUrl: string;
  private readonly token?: string;
  private readonly timeoutMs: number;
  private readonly fetchFn: typeof fetch;

  constructor(options: XujiClientOptions = {}) {
    this.baseUrl = (options.baseUrl ?? "http://127.0.0.1:8787").replace(/\/+$/, "");
    this.token = options.token;
    this.timeoutMs = options.timeoutMs ?? 10_000;
    const f = options.fetch ?? globalThis.fetch;
    if (!f) throw new Error("当前运行时没有全局 fetch，请传入 options.fetch（Node >= 18 自带）");
    this.fetchFn = f;
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    let resp: Response;
    try {
      resp = await this.fetchFn(`${this.baseUrl}${path}`, {
        method,
        headers: {
          "Content-Type": "application/json",
          ...(this.token ? { Authorization: `Bearer ${this.token}` } : {}),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      });
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      throw new XujiError(0, "network_error", `连接 xuji-http 失败（${this.baseUrl}）: ${msg}`);
    } finally {
      clearTimeout(timer);
    }
    const text = await resp.text();
    let data: unknown;
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      throw new XujiError(resp.status, "invalid_response", `服务端返回非 JSON: ${text.slice(0, 200)}`);
    }
    if (!resp.ok) {
      const err = (data as { error?: { code?: string; message?: string } }).error;
      throw new XujiError(
        resp.status,
        err?.code ?? "http_error",
        err?.message ?? `HTTP ${resp.status}`,
      );
    }
    return data as T;
  }

  /** 健康检查（不需令牌）。 */
  health(): Promise<{ ok: boolean; service: string; version: string }> {
    return this.request("GET", "/healthz");
  }

  /** 记录一轮对话文本，本地零 Token 抽取事实入库。 */
  record(subject: string, role: string, text: string): Promise<RecordReport> {
    return this.request("POST", "/v1/record", { subject, role, text });
  }

  /**
   * 按预算装配注入文本 + 溯源账。budget 默认 600，钳制 200–2000。
   * injection/summaries 经 owner 硬过滤，可拼进 prompt；本 SDK 不返回
   * 原始对话历史。宿主自备的对话历史未经 owner 过滤，勿当安全记忆直拼。
   */
  recall(subject: string, query: string, budget?: number): Promise<RecallReport> {
    return this.request("POST", "/v1/recall", { subject, query, budget });
  }

  /** 手动钉一条记忆，返回条目 id。 */
  async remember(subject: string, text: string, layer: Layer = "active"): Promise<string> {
    const r = await this.request<{ entry_id: string }>("POST", "/v1/remember", {
      subject,
      text,
      layer,
    });
    return r.entry_id;
  }

  /** 按 id 删除一条记忆（只作用于该主体），返回是否删到。 */
  async forget(subject: string, entryId: string): Promise<boolean> {
    const r = await this.request<{ forgotten: boolean }>("POST", "/v1/forget", {
      subject,
      entry_id: entryId,
    });
    return r.forgotten;
  }

  /** 列该主体全部记忆条目（含已被替代的旧值）。 */
  inspect(subject: string): Promise<InspectReport> {
    return this.request("GET", `/v1/inspect?subject=${encodeURIComponent(subject)}`);
  }

  /** 导出该主体记忆资产包（JSON，不含任何密钥）。 */
  export(subject: string): Promise<ExportPackage> {
    return this.request("POST", "/v1/export", { subject });
  }

  /** 导入资产包到指定主体（覆盖现有记忆；落点以 subject 参数为准）。 */
  async import(subject: string, pkg: ExportPackage): Promise<number> {
    const r = await this.request<{ imported_entries: number }>("POST", "/v1/import", {
      subject,
      package: pkg,
    });
    return r.imported_entries;
  }
}
