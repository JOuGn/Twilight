import { defineStore } from 'pinia';
import { getSeries } from '@/api/series';
import type { SeriesPack } from '@/types/series';
import { computeDrawdown } from '@/utils/drawdown';

const CACHE_LIMIT = 20;

export const useSeriesStore = defineStore('series', {
  state: () => ({
    packs: new Map<string, SeriesPack>(),
    currentCode: '',
    activeFactors: [] as string[],
    windowRange: [0, 100] as [number, number],
    loading: false,
    error: '' as string,
  }),
  getters: {
    current(state): SeriesPack | null {
      return state.packs.get(state.currentCode) ?? null;
    },
    drawdown(): (number | null)[] {
      const pack = this.current as SeriesPack | null;
      return pack ? computeDrawdown(pack.nav) : [];
    },
    factorKeys(): string[] {
      const pack = this.current as SeriesPack | null;
      return pack ? Object.keys(pack.factors) : [];
    },
  },
  actions: {
    async select(code: string) {
      this.currentCode = code;
      this.error = '';
      if (this.packs.has(code)) {
        this.touch(code);
        return;
      }
      this.loading = true;
      try {
        const pack = await getSeries(code, '5y');
        this.packs.set(code, pack);
        this.evict();
      } catch (exc) {
        this.error = exc instanceof Error ? exc.message : String(exc);
      } finally {
        this.loading = false;
      }
    },
    touch(code: string) {
      const pack = this.packs.get(code);
      if (pack === undefined) return;
      this.packs.delete(code);
      this.packs.set(code, pack);
    },
    evict() {
      while (this.packs.size > CACHE_LIMIT) {
        const oldest = this.packs.keys().next().value;
        if (oldest === undefined) break;
        this.packs.delete(oldest);
      }
    },
    toggleFactor(name: string) {
      const idx = this.activeFactors.indexOf(name);
      if (idx >= 0) this.activeFactors.splice(idx, 1);
      else this.activeFactors.push(name);
    },
  },
});
