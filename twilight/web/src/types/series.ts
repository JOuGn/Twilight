export interface SeriesPack {
  code: string;
  name: string;
  start: string;
  end: string;
  dates: string[];
  nav: (number | null)[];
  ret: (number | null)[];
  factors: Record<string, (number | null)[]>;
}

export type RangeKey = '1y' | '3y' | '5y';
