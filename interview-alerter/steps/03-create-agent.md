# Step 3 · Create the agent

**Where:** Agent Studio → **Create from scratch**

| Field | Paste |
|---|---|
| Agent name | `Interview Alerter` |
| Description | `Watches new Gmail interview mail sent by a script and sends one Telegram alert per real interview step.` |
| Model configuration | `Zoho-Hosted` |
| Model | `Qwen 3.5 122B MoE` (a standard model, covered by the free 30M tokens/month) |
| Agent role | `Job-search assistant` |
| Tools | add `telegram_sendMessage` (group **IA Alerts**) |
| Knowledge base | none |

The instruction goes in Step 4.

---
[⬅ All steps](../README.md)

