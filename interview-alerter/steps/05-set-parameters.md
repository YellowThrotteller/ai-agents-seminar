# Step 5 · Set Parameters (fixed values)

**Where:** your agent → Connectors → **Set Parameters** (it also appears again when you deploy)

| Parameter | Source | Value |
|---|---|---|
| `bot_path` | **Constant** | 🔒 `bot` + your token |
| `chat_id` | **Constant** | 🔒 your chat ID |
| `parse_mode` | **Constant** | `HTML` |
| `disable_web_page_preview` | **Constant** | `true` |
| `text` | **Model** | (the agent writes the alert) |

✅ Tick `parse_mode` and `disable_web_page_preview`: they are unticked by default.

**Why:** if `parse_mode` is left to the model, it sends it only sometimes, and alerts arrive with raw `<b>` tags.

---
[⬅ All steps](../README.md)

