// 用講的查數字：全部只能看。算法在網站後端（src/twswing/web/look.py），這裡只轉過去。
// 個股、美股大盤、模擬帳戶不是你的帳，每條連線都看得到；賣出的賺賠要勾「持倉」、淨資產要勾「現金和信貸」才有。
import { z } from "zod";

const READ = { readOnlyHint: true };
const DAY = z.string().regex(/^\d{4}-\d{2}-\d{2}$/).optional();

export function registerLook(server, areas, site) {
  const tool = (name, title, description, inputSchema, path) => server.registerTool(name, { title, annotations: READ, description: `${description}唯讀。`, ...(inputSchema && { inputSchema }) }, async (args) => { // 沒有參數的工具，第一個拿到的是連線資訊，不能轉過去
    const ask = Object.entries(inputSchema ? args : {}).filter(([, v]) => v != null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
    try {
      const resp = await site(`/api/look/${path}${ask && `?${ask}`}`), data = await resp.json().catch(() => null);
      if (resp.ok && data) return { content: [{ type: "text", text: JSON.stringify(data, null, 1) }] };
      throw new Error(typeof data?.detail === "string" ? data.detail : `網站後端沒有回應（${resp.status}），請 30 秒後再試`);
    } catch (e) {
      return { content: [{ type: "text", text: String(e.message ?? e) }], isError: true };
    }
  });

  tool("get_stock", "查一檔股票", "一檔台股、美股或 ETF 的近況：收盤、漲跌、均線乖離率、距52週高點、最近 10 天收盤；台股有法人和月營收，美股有本益比和下次財報日。數字是最近一個收盤日的，不是即時。",
    { q: z.string().min(1).max(40).describe("代號或名稱，口語的也可以：0050、台積電、正2、NVDA") }, "stock");
  tool("get_us_market", "美股大盤", "美股最近一個收盤日：指數、標普 500 有幾成在均線上、類股、漲跌幅排行、QQQ 200 日線策略目前的狀態。", null, "us");
  tool("get_paper_accounts", "模擬帳戶", "網站的模擬帳戶（模擬交易，不是使用者的持股）：台股各種配置、美股的策略和長期持有，各自的損益和報酬率；還有隔日沖三版（overnight）的績效，和最近 5 天各選了哪一檔或不買、為什麼。", null, "paper");
  if (areas.includes("holdings")) {
    tool("get_sold", "已實現損益", "使用者已賣出股票的已實現損益。沒說期間就是今年到今天，1～3 月是去年 1/1 到今天（回傳的 since 就是從哪天算）；可以只看一檔。", {
      since: DAY.describe("從哪天 YYYY-MM-DD"), until: DAY.describe("到哪天 YYYY-MM-DD"), q: z.string().max(40).optional().describe("只看哪一檔：代號或名稱") }, "sold");
  }
  if (areas.includes("money")) {
    tool("get_net_worth", "淨資產走勢", "使用者的淨資產（台股、美股、現金、信貸）最近一次的總數，和一週、一個月、三個月前比變多少。只有他打開網站的那天才有紀錄。", null, "worth");
  }
}
