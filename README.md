# Scaled-Ads-Campaign-Measurement-Partner-Analytics-Portal
Full-stack web dashboard in TypeScript, Angular, PostgreSQL, and Python REST APIs tracking campaign ROI, impressions, CTR, and conversion lift across simulated advertiser accounts. Designed normalized SQL schemas, indexing strategies, and automated pipelines for sub-second query responses and self-service stakeholder reporting.
name: CI
on: [push, pull_request]
jobs:
  verify-backend:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16-alpine
        env:
          POSTGRES_USER: ads_user
          POSTGRES_PASSWORD: ads_pass
          POSTGRES_DB: ads_analytics
        ports: ["5432:5432"]
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
      redis:
        image: redis:7-alpine
        ports: ["6379:6379"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r backend/requirements.txt ruff pytest
      - run: ruff check backend/
      - run: pytest backend/tests/ -v
