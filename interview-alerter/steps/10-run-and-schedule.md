# Step 10 · Run it + put it on a timer

1. Send yourself a test mail (To: your own Gmail).
   Subject:
```
[IA TEST] Interview invitation - Data Analyst at Acme Analytics
```
   Body:
```
Dear Candidate,
We are pleased to invite you to the Technical Round 1 for the Data Analyst role at Acme Analytics.
Date: Friday, 19 December 2026
Time: 3:00 PM IST (45 minutes)
Mode: Google Meet - https://meet.google.com/abc-defg-hij
Please confirm your availability by replying to this mail.
Regards,
Priya Raman, Talent Acquisition
```
2. Apps Script → function **checkInterviewMail** → Run → your phone buzzes 📱
   Log: `Sent 1 mail(s) to the agent. HTTP 200. Agent says: {"checked":1,"alerted":1,...}`
3. Run it again → `No new interview mail.` (no duplicates)
4. Function **installTrigger** → Run → it now runs every 10 minutes, by itself
5. To switch it off later: run **removeTrigger**

---
[⬅ All steps](../README.md)

