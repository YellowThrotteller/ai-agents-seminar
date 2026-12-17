# Step 9 · Zoho Self Client + Apps Script

### A. Apps Script project (do this first: the Zoho code expires in 10 minutes)
1. Open **[script.google.com](https://script.google.com/)** → **New project** → rename it `Interview Alerter`
2. Delete everything in `Code.gs` and paste **[⬇ Code.gs](../files/Code.gs)** (open it → copy all)
3. Project Settings ⚙ → Time zone: `(GMT+05:30) India Standard Time`
4. Script properties → add these (names exactly as written):

| Property | Value |
|---|---|
| `ZIA_ORG_ID` | 🔒 from Step 8 |
| `ZIA_AGENT_ID` | 🔒 from Step 8 |
| `ZIA_VERSION_ID` | 🔒 from Step 8 |
| `ZOHO_CLIENT_ID` | 🔒 from B below |
| `ZOHO_CLIENT_SECRET` | 🔒 from B below |
| `ZOHO_GRANT_CODE` | 🔒 from B below (used once) |

Outside India? Also add `ZOHO_ACCOUNTS` = `https://accounts.zoho.com` and `ZIA_API` = `https://ziaagents.zoho.com`

### B. Zoho Self Client
1. Open **[api-console.zoho.in](https://api-console.zoho.in/)** (or api-console.zoho.com) → **Self Client** → Create
2. **Client Secret** tab → copy the Client ID and Client Secret into the properties above
3. **Generate Code** tab:
   - Scope:
```
ZiaAgents.agents.TRIGGER
```
   - Time duration: `10 minutes` · Description: `Interview Alerter`
4. Copy the code into `ZOHO_GRANT_CODE`, **save the properties**

### C. Run setup (within 10 minutes)
Choose the function **setup** → **Run** → allow access (**tick the Gmail box!**). Google warns "unverified app": that's normal for your own script (Advanced → Go to Interview Alerter).

Log: `Setup done: refresh token saved...` ✅

---
[⬅ All steps](../README.md)

