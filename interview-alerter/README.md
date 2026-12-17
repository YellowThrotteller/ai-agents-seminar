# Interview Alerter: a free AI agent that never lets you miss an interview

Built live at the *Agents: Your Next Career Move* seminar (The American College, M.Sc. Data Science).

Every 10 minutes, a free **Google Apps Script** finds new interview mail in your Gmail and sends it to a **Zia Agents** agent. The agent picks out the company, role, round, time, mode and link, and sends a **Telegram** alert to your phone. It never replies, deletes or marks mail read. **Cost: ₹0** (free tiers).

```
Gmail → Apps Script (every 10 min) → Zia agent (instructions + guardrails) → telegram_sendMessage → 📱
```

## Before you start
- A Gmail account
- A free Zia Agents account: [zoho.com/agents](https://www.zoho.com/agents/) (Sign in with Google)
- Telegram on your phone
- [script.google.com](https://script.google.com/) (same Google account)

## The 11 steps (copy-ready values on each page)
1. [Telegram bot](steps/01-telegram-bot.md)
2. [Connection + Telegram tool](steps/02-connection-and-tool.md)
3. [Create the agent](steps/03-create-agent.md)
4. [Instructions](steps/04-instructions.md)
5. [Set Parameters (fixed values)](steps/05-set-parameters.md)
6. [Guardrails](steps/06-guardrails.md)
7. [Test in the builder](steps/07-test-in-builder.md)
8. [Deploy + note 3 IDs](steps/08-deploy-and-ids.md)
9. [Zoho Self Client + Apps Script](steps/09-self-client-and-script.md)
10. [Run it + put it on a timer](steps/10-run-and-schedule.md)
11. [Try to break it](steps/11-break-it.md)

## Files
| File | What |
|---|---|
| [telegram_sendMessage.yaml](files/telegram_sendMessage.yaml) | The Telegram tool (upload in Step 2) |
| [agent_instructions.txt](files/agent_instructions.txt) | The agent's instructions (Step 4) |
| [test_payload.txt](files/test_payload.txt) | 3 test mails for the builder (Step 7) |
| [Code.gs](files/Code.gs) | The Apps Script (Step 9) |
| [ntfy_push.yaml](files/ntfy_push.yaml) | Optional: push notifications through ntfy |

## Common mistakes
1. `parse_mode` left to the model → raw `<b>` tags. Make it a **Constant**.
2. Redeploy = new version ID → update `ZIA_VERSION_ID`.
3. The Integrate tab's `/trigger` call needs a session ID; the script uses the documented `/agents/query`.
4. Gmail box unticked on Google's permission screen → setup fails.
5. Apps Script waits ~60 seconds → the script sends at most 3 mails per run.

🔒 Never commit your tokens, secrets or IDs. They live only in ZAS Set Parameters and Apps Script properties.
