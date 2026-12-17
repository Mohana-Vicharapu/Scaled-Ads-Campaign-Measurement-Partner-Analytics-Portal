import { Injectable, computed, inject, signal } from '@angular/core';
import { HttpClient, HttpErrorResponse, HttpHeaders, HttpResponse } from '@angular/common/http';
import { forkJoin } from 'rxjs';
import {
  BatchIngestResult,
  CampaignItem,
  ChannelBreakdownItem,
  ChannelResponse,
  ExperimentResult,
  KpiSummary,
  getSandboxData,
} from './demo-data';

export interface IngestTrace {
  status: number;
  latencyMs: number;
  requestId: string;
  body: BatchIngestResult | { detail: unknown };
}

@Injectable({ providedIn: 'root' })
export class AnalyticsStore {
  private http = inject(HttpClient);

  readonly selectedChannel = signal<string>('');
  readonly loading = signal<boolean>(false);
  readonly error = signal<string | null>(null);
  readonly sandboxMode = signal<boolean>(false);

  readonly kpis = signal<KpiSummary | null>(null);
  readonly lift = signal<ExperimentResult | null>(null);
  readonly channels = signal<ChannelBreakdownItem[]>([]);
  readonly campaigns = signal<CampaignItem[]>([]);
  readonly accountName = signal<string>('Acme Global Retail');

  readonly lastRequestId = signal<string>('—');
  readonly lastLatencyMs = signal<number | null>(null);

  readonly ingestLoading = signal<boolean>(false);
  readonly lastIngestTrace = signal<IngestTrace | null>(null);
  private sandboxIdemKeys = new Map<string, BatchIngestResult>();

  readonly liftBadge = computed(() => {
    const res = this.lift();
    if (!res) return 'No Experiment Data';
    if (res.srm_detected) return 'Invalid Split (SRM Detected)';
    return res.is_significant
      ? `Statistically Significant (+${res.relative_lift_pct}%)`
      : 'Inconclusive (p >= 0.05)';
  });

  readonly conversionRatePct = computed(() => {
    const k = this.kpis();
    if (!k || k.clicks <= 0) return 0;
    return Number(((k.conversions / k.clicks) * 100).toFixed(2));
  });

  readonly cpaFormatted = computed(() => {
    const k = this.kpis();
    if (!k || k.conversions <= 0) return '0.0000';
    return (parseFloat(k.spend) / k.conversions).toFixed(4);
  });

  loadDashboard(apiKey: string, channel = ''): void {
    this.selectedChannel.set(channel);
    this.loading.set(true);
    this.error.set(null);

    const headers = new HttpHeaders({ 'X-API-Key': apiKey });
    const params: Record<string, string> = channel ? { channel } : {};
    const started = performance.now();

    forkJoin({
      kpis: this.http.get<KpiSummary>('./v1/analytics/kpis', {
        headers,
        params,
        observe: 'response',
      }),
      lift: this.http.get<ExperimentResult>('./v1/analytics/experiment-lift', {
        headers,
        params,
        observe: 'response',
      }),
      breakdown: this.http.get<ChannelResponse>('./v1/analytics/channels', {
        headers,
        observe: 'response',
      }),
    }).subscribe({
      next: ({ kpis, lift, breakdown }) => {
        this.sandboxMode.set(false);
        this.kpis.set(kpis.body);
        this.lift.set(lift.body);
        if (breakdown.body) {
          this.channels.set(breakdown.body.channels);
          this.campaigns.set(breakdown.body.campaigns);
          this.accountName.set(breakdown.body.account_name);
        }
        const reqId = kpis.headers.get('X-Request-ID') || '—';
        this.lastRequestId.set(reqId);
        this.lastLatencyMs.set(Number((performance.now() - started).toFixed(1)));
        this.loading.set(false);
      },
      error: (err: HttpErrorResponse) => {
        // Fallback cleanly to interactive sandbox if no backend server is attached (e.g. GitHub Pages)
        if (err.status === 0 || err.status === 404 || err.status === 502 || err.status === 504) {
          const demo = getSandboxData(channel);
          this.sandboxMode.set(true);
          this.kpis.set(demo.kpis);
          this.lift.set(demo.lift);
          this.channels.set(demo.channels.channels);
          this.campaigns.set(demo.channels.campaigns);
          this.accountName.set(demo.channels.account_name);
          this.lastRequestId.set(`sbx-${Math.random().toString(16).slice(2, 10)}`);
          this.lastLatencyMs.set(2.4);
          this.loading.set(false);
          return;
        }

        const msg =
          (err.error && typeof err.error === 'object' && 'detail' in err.error
            ? String(err.error.detail)
            : err.message) || 'Failed to load analytics';
        this.error.set(`HTTP ${err.status}: ${msg}`);
        this.loading.set(false);
      },
    });
  }

  submitSampleBatch(
    apiKey: string,
    payload: {
      event_id: string;
      campaign_id: number;
      metric_date: string;
      impressions: number;
      clicks: number;
      conversions: number;
      spend: string;
      revenue: string;
    },
    idempotencyKey: string,
  ): void {
    this.ingestLoading.set(true);
    const started = performance.now();

    if (this.sandboxMode()) {
      const latencyMs = Number((performance.now() - started + 3.2).toFixed(1));
      const reqId = `sbx-${Math.random().toString(16).slice(2, 10)}`;
      if (payload.clicks > payload.impressions || payload.conversions > payload.clicks) {
        this.lastIngestTrace.set({
          status: 422,
          latencyMs,
          requestId: reqId,
          body: { detail: 'Funnel invariant violated: clicks <= impressions and conversions <= clicks required' },
        });
        this.ingestLoading.set(false);
        return;
      }
      const existing = this.sandboxIdemKeys.get(idempotencyKey);
      if (existing) {
        this.lastIngestTrace.set({
          status: 202,
          latencyMs,
          requestId: reqId,
          body: { ...existing, idempotent_replay: true },
        });
        this.ingestLoading.set(false);
        return;
      }
      const res: BatchIngestResult = {
        received: 1,
        inserted: 1,
        duplicates_ignored: 0,
        idempotent_replay: false,
      };
      this.sandboxIdemKeys.set(idempotencyKey, res);
      this.lastIngestTrace.set({ status: 202, latencyMs, requestId: reqId, body: res });
      this.ingestLoading.set(false);
      return;
    }

    const headers = new HttpHeaders({
      'X-API-Key': apiKey,
      'Idempotency-Key': idempotencyKey,
    });

    this.http
      .post<BatchIngestResult>('./v1/events/batch', [payload], {
        headers,
        observe: 'response',
      })
      .subscribe({
        next: (resp: HttpResponse<BatchIngestResult>) => {
          this.lastIngestTrace.set({
            status: resp.status,
            latencyMs: Number((performance.now() - started).toFixed(1)),
            requestId: resp.headers.get('X-Request-ID') || '—',
            body: resp.body!,
          });
          this.ingestLoading.set(false);
          this.loadDashboard(apiKey, this.selectedChannel());
        },
        error: (err: HttpErrorResponse) => {
          this.lastIngestTrace.set({
            status: err.status,
            latencyMs: Number((performance.now() - started).toFixed(1)),
            requestId: err.headers?.get('X-Request-ID') || '—',
            body: err.error || { detail: err.message },
          });
          this.ingestLoading.set(false);
        },
      });
  }
}
