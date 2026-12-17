export interface KpiSummary {
  account_name?: string;
  impressions: number;
  clicks: number;
  conversions: number;
  spend: string;
  revenue: string;
  ctr_percent: number;
  roi_percent: number;
  cache: string;
}

export interface ExperimentResult {
  control_cvr: number;
  treatment_cvr: number;
  relative_lift_pct: number;
  z_score: number;
  p_value: number;
  srm_chi_square: number;
  srm_detected: boolean;
  is_significant: boolean;
}

export interface ChannelBreakdownItem {
  channel: string;
  impressions: number;
  clicks: number;
  conversions: number;
  spend: string;
  revenue: string;
  ctr_percent: number;
  roi_percent: number;
  experiment: ExperimentResult | null;
}

export interface CampaignItem {
  campaign_id: number;
  campaign_name: string;
  channel: string;
  experiment_group: string;
  status: string;
}

export interface ChannelResponse {
  account_name: string;
  channels: ChannelBreakdownItem[];
  campaigns: CampaignItem[];
}

export interface BatchIngestResult {
  received: number;
  inserted: number;
  duplicates_ignored: number;
  idempotent_replay: boolean;
}

export const DEMO_API_KEY = 'acme_live_partner_secret_key_998877';

const SANDBOX_CHANNELS: ChannelBreakdownItem[] = [
  {
    channel: 'Search',
    impressions: 1412800,
    clicks: 81942,
    conversions: 8358,
    spend: '76206.0600',
    revenue: '459690.0000',
    ctr_percent: 5.8,
    roi_percent: 503.22,
    experiment: {
      control_cvr: 0.531,
      treatment_cvr: 0.6522,
      relative_lift_pct: 22.82,
      z_score: 9.3941,
      p_value: 0.0,
      srm_chi_square: 0.2814,
      srm_detected: false,
      is_significant: true,
    },
  },
  {
    channel: 'YouTube',
    impressions: 2684500,
    clicks: 48321,
    conversions: 1933,
    spend: '26576.5500',
    revenue: '88918.0000',
    ctr_percent: 1.8,
    roi_percent: 234.57,
    experiment: {
      control_cvr: 0.0715,
      treatment_cvr: 0.0731,
      relative_lift_pct: 2.24,
      z_score: 0.4492,
      p_value: 0.653288,
      srm_chi_square: 241605.0,
      srm_detected: true,
      is_significant: false,
    },
  },
  {
    channel: 'Display',
    impressions: 982400,
    clicks: 13754,
    conversions: 578,
    spend: '5776.6800',
    revenue: '22542.0000',
    ctr_percent: 1.4,
    roi_percent: 290.22,
    experiment: {
      control_cvr: 0.0581,
      treatment_cvr: 0.0596,
      relative_lift_pct: 2.58,
      z_score: 0.3084,
      p_value: 0.757778,
      srm_chi_square: 0.8421,
      srm_detected: false,
      is_significant: false,
    },
  },
  {
    channel: 'Shopping',
    impressions: 318600,
    clicks: 14656,
    conversions: 1641,
    spend: '10992.0000',
    revenue: '111588.0000',
    ctr_percent: 4.6,
    roi_percent: 915.17,
    experiment: {
      control_cvr: 0.4612,
      treatment_cvr: 0.569,
      relative_lift_pct: 23.37,
      z_score: 4.2118,
      p_value: 0.000025,
      srm_chi_square: 0.491,
      srm_detected: false,
      is_significant: true,
    },
  },
];

export const SANDBOX_CAMPAIGNS: CampaignItem[] = [
  { campaign_id: 1, campaign_name: 'Search - Brand Exact (Control)', channel: 'Search', experiment_group: 'control', status: 'active' },
  { campaign_id: 2, campaign_name: 'Search - Smart Bidding v2 (Treatment)', channel: 'Search', experiment_group: 'treatment', status: 'active' },
  { campaign_id: 3, campaign_name: 'YouTube - In-Stream (Control)', channel: 'YouTube', experiment_group: 'control', status: 'active' },
  { campaign_id: 4, campaign_name: 'YouTube - Shorts Hook (Treatment)', channel: 'YouTube', experiment_group: 'treatment', status: 'active' },
  { campaign_id: 5, campaign_name: 'Display - Retargeting Core (Control)', channel: 'Display', experiment_group: 'control', status: 'active' },
  { campaign_id: 6, campaign_name: 'Display - Dynamic Creative (Treatment)', channel: 'Display', experiment_group: 'treatment', status: 'active' },
  { campaign_id: 7, campaign_name: 'Shopping - Standard Feed (Control)', channel: 'Shopping', experiment_group: 'control', status: 'active' },
  { campaign_id: 8, campaign_name: 'Shopping - PMax Signal Boost (Treatment)', channel: 'Shopping', experiment_group: 'treatment', status: 'active' },
];

export function getSandboxData(channel: string): {
  kpis: KpiSummary;
  lift: ExperimentResult;
  channels: ChannelResponse;
} {
  const channelsResp: ChannelResponse = {
    account_name: 'Acme Global Retail',
    channels: SANDBOX_CHANNELS,
    campaigns: SANDBOX_CAMPAIGNS,
  };

  if (channel) {
    const found = SANDBOX_CHANNELS.find((c) => c.channel === channel) ?? SANDBOX_CHANNELS[0];
    return {
      kpis: {
        account_name: 'Acme Global Retail',
        impressions: found.impressions,
        clicks: found.clicks,
        conversions: found.conversions,
        spend: found.spend,
        revenue: found.revenue,
        ctr_percent: found.ctr_percent,
        roi_percent: found.roi_percent,
        cache: 'HIT',
      },
      lift: found.experiment!,
      channels: channelsResp,
    };
  }

  const totals = SANDBOX_CHANNELS.reduce(
    (acc, item) => ({
      impressions: acc.impressions + item.impressions,
      clicks: acc.clicks + item.clicks,
      conversions: acc.conversions + item.conversions,
      spend: acc.spend + parseFloat(item.spend),
      revenue: acc.revenue + parseFloat(item.revenue),
    }),
    { impressions: 0, clicks: 0, conversions: 0, spend: 0, revenue: 0 },
  );

  return {
    kpis: {
      account_name: 'Acme Global Retail',
      impressions: totals.impressions,
      clicks: totals.clicks,
      conversions: totals.conversions,
      spend: totals.spend.toFixed(4),
      revenue: totals.revenue.toFixed(4),
      ctr_percent: Number(((totals.clicks / totals.impressions) * 100).toFixed(2)),
      roi_percent: Number((((totals.revenue - totals.spend) / totals.spend) * 100).toFixed(2)),
      cache: 'HIT',
    },
    lift: {
      control_cvr: 0.2141,
      treatment_cvr: 0.2589,
      relative_lift_pct: 20.92,
      z_score: 10.142,
      p_value: 0.0,
      srm_chi_square: 74512.4,
      srm_detected: true,
      is_significant: false,
    },
    channels: channelsResp,
  };
}
