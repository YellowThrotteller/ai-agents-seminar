# Step 2 · Connection + Telegram tool

**Where:** [Zia Agents](https://www.zoho.com/agents/) → Settings → Connections, then Tools

### A. Connection (ZAS has no "No auth", so use a dummy API key)
| Field | Paste |
|---|---|
| Service name | `IA Dummy Key` |
| Authentication type | `API Key` |
| Parameter type | `Query String` |
| Parameter key | `unused_no_auth` |
| Connection name | `IA Dummy Key` |
| Key value (when you authenticate) | `none` |

### B. Tool
1. Tools → Custom Tools → **Create**
2. Tool group name:
```
IA Alerts
```
3. Description:
```
Sends interview alerts to my phone through Telegram.
```
4. Upload this YAML file: **[⬇ telegram_sendMessage.yaml](../files/telegram_sendMessage.yaml)** (open it, then use the download button ⬇ at the top right)
5. **Validate** → choose connection `IA Dummy Key` → **Save**
6. **Test** with: `text` = `<b>Test</b> from Interview Alerter`, `parse_mode` = `HTML`, plus your `bot_path` and `chat_id`
7. Phone buzzes → **Mark as Ready** ✅

> 🔒 **Your private values** (never share them in a group, a screenshot or a public repo):
> - `bot_path` = the word `bot` followed straight by your token, for example `bot123456789:AAH...`
> - `chat_id` = your chat ID

---
[⬅ All steps](../README.md)

