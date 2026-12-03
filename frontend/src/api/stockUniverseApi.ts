import { requestJson } from "./httpClient";

export interface UniverseStock {
  ticker: string;
  company_name: string;
  sector: string;
}

export interface StockIndexInfo {
  id: string;
  name: string;
  category: "broad" | "sector";
  size: number;
}

export const stockUniverseApi = {
  getDefaultUniverse: () => requestJson<UniverseStock[]>("/api/stocks/default-universe"),
  listIndices: () => requestJson<StockIndexInfo[]>("/api/stocks/indices"),
  getIndexConstituents: (indexId: string) =>
    requestJson<UniverseStock[]>(`/api/stocks/indices/${encodeURIComponent(indexId)}/constituents`),
};
