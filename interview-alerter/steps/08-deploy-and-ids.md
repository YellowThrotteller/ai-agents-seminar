# Step 8 · Deploy + note 3 IDs

1. **Deploy** → **Deploy Using Connection** → check the Set Parameters constants → connection `IA Dummy Key` → Deploy
2. Note these three values:

| Value | Where to find it |
|---|---|
| 🔒 `ZIA_ORG_ID` | agent → **Integrate → Agent API** (the `X-ZIAAGENTS-ORG` header), or the number in your ZAS web address |
| 🔒 `ZIA_AGENT_ID` | the number under the agent's name |
| 🔒 `ZIA_VERSION_ID` | agent → **Versions** tab → the deployed version |

OAuth scope (copy):
```
ZiaAgents.agents.TRIGGER
```

⚠ **Every redeploy creates a new version ID.** Update it in Apps Script (Step 9).

---
[⬅ All steps](../README.md)

