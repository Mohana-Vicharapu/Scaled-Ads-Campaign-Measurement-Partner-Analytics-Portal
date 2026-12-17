import { CommonModule, CurrencyPipe, DecimalPipe } from '@angular/common';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AnalyticsStore } from '../services/analytics.store';
import { DEMO_API_KEY } from '../services/demo-data';

type PortalTab = 'overview' | 'ingestion' | 'architecture';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [CommonModule, FormsModule, CurrencyPipe, DecimalPipe],
  templateUrl: './dashboard.component.html',
  styleUrl: './dashboard.component.css',
})
export class DashboardComponent implements OnInit {
  readonly store = inject(AnalyticsStore);

  readonly creatorName = 'Mohana Vicharapu';
  readonly creatorEmail = '2420030059cse@gmail.com';

  readonly activeTab = signal<PortalTab>('overview');
  readonly showApiKey = signal<boolean>(false);
  readonly emailCopied = signal<boolean>(false);

  apiKeyInput = DEMO_API_KEY;
  readonly channelOptions = ['', 'Search', 'YouTube', 'Display', 'Shopping'];

  // Interactive Ingestion Tester state
  ingestCampaignId = 2;
  ingestDate = '2026-06-15';
  ingestImpressions = 1500;
  ingestClicks = 95;
  ingestConversions = 12;
  ingestSpend = '48.2550';
  ingestRevenue = '640.7500';
  ingestIdempotencyKey = `idem-${Math.random().toString(16).slice(2, 12)}`;
  ingestEventId = `evt_${Math.random().toString(16).slice(2, 14)}`;

  readonly barScale = computed(() => {
    const exp = this.store.lift();
    if (!exp) return { controlPct: 0, treatmentPct: 0 };
    const maxVal = Math.max(exp.control_cvr, exp.treatment_cvr, 0.01);
    return {
      controlPct: Math.min(100, (exp.control_cvr / maxVal) * 100),
      treatmentPct: Math.min(100, (exp.treatment_cvr / maxVal) * 100),
    };
  });

  readonly funnelWidths = computed(() => {
    const k = this.store.kpis();
    if (!k || k.impressions <= 0) {
      return { imprPct: 0, clickPct: 0, convPct: 0 };
    }
    const clickRatio = (k.clicks / k.impressions) * 100;
    const convRatio = (k.conversions / k.impressions) * 100;
    return {
      imprPct: 100,
      clickPct: Math.max(8, Math.min(100, clickRatio * 6)),
      convPct: Math.max(4, Math.min(100, convRatio * 28)),
    };
  });

  ngOnInit(): void {
    this.refresh();
  }

  setTab(tab: PortalTab): void {
    this.activeTab.set(tab);
  }

  toggleKeyVisibility(): void {
    this.showApiKey.update((v) => !v);
  }

  useDemoKey(): void {
    this.apiKeyInput = DEMO_API_KEY;
    this.refresh();
  }

  onChannelChange(channel: string): void {
    this.store.loadDashboard(this.apiKeyInput.trim() || DEMO_API_KEY, channel);
  }

  refresh(): void {
    const key = this.apiKeyInput.trim();
    if (!key) return;
    this.store.loadDashboard(key, this.store.selectedChannel());
  }

  submitValidEvent(newKeys = true): void {
    if (newKeys) {
      this.ingestEventId = `evt_${Math.random().toString(16).slice(2, 14)}`;
      this.ingestIdempotencyKey = `idem-${Math.random().toString(16).slice(2, 12)}`;
    }
    this.store.submitSampleBatch(
      this.apiKeyInput.trim() || DEMO_API_KEY,
      {
        event_id: this.ingestEventId,
        campaign_id: Number(this.ingestCampaignId),
        metric_date: this.ingestDate,
        impressions: Number(this.ingestImpressions),
        clicks: Number(this.ingestClicks),
        conversions: Number(this.ingestConversions),
        spend: this.ingestSpend,
        revenue: this.ingestRevenue,
      },
      this.ingestIdempotencyKey,
    );
  }

  replayIdempotentEvent(): void {
    this.submitValidEvent(false);
  }

  testInvalidFunnel(): void {
    this.store.submitSampleBatch(
      this.apiKeyInput.trim() || DEMO_API_KEY,
      {
        event_id: `evt_bad_${Math.random().toString(16).slice(2, 10)}`,
        campaign_id: Number(this.ingestCampaignId),
        metric_date: this.ingestDate,
        impressions: 100,
        clicks: 150,
        conversions: 5,
        spend: '10.0000',
        revenue: '20.0000',
      },
      `idem-bad-${Math.random().toString(16).slice(2, 10)}`,
    );
  }

  copyEmail(): void {
    if (navigator?.clipboard) {
      navigator.clipboard.writeText(this.creatorEmail);
      this.emailCopied.set(true);
      setTimeout(() => this.emailCopied.set(false), 2000);
    }
  }
}
