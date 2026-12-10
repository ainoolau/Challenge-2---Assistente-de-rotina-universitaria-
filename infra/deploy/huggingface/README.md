---
title: Vezo API
emoji: 🟣
colorFrom: purple
colorTo: green
sdk: docker
app_port: 8000
startup_duration_timeout: 15m
short_description: API FastAPI + RAG Multimodal + Motor Determinístico do Vezo
---

# Vezo Backend API (Hugging Face Spaces — Docker)

Container FastAPI do projeto **Vezo** (Challenge 2 — Residência em IA UnB / Instituto Eldorado / Softex).

- **Healthcheck:** `GET /health`
- **Swagger / OpenAPI:** `GET /docs`
- **Guia completo de configuração de Secrets e variáveis:** veja `docs/deploy_mvp.md` no repositório principal.
