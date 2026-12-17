# Step 1 · Create your Telegram bot

**Time:** 3 minutes · **Where:** the Telegram app on your phone, plus a browser

1. Open **[@BotFather](https://t.me/BotFather)** (blue verified tick).
2. Send:
```
/newbot
```
3. **Name** (copy):
```
Interview Alerter
```
4. **Username:** anything ending in `bot`, for example `yourname_interview_alert_bot`.
5. BotFather replies with a **token** like `123456789:AAH...`. Keep it safe.
6. Open your new bot, press **Start**, and send `hi`.
7. Find your **chat ID**. Open this in a browser with your token in place of `<TOKEN>`:
```
https://api.telegram.org/bot<TOKEN>/getUpdates
```
   Copy the number after `"chat":{"id":`
8. Test it: your phone should buzz.
```
https://api.telegram.org/bot<TOKEN>/sendMessage?chat_id=<CHAT_ID>&text=Hello%20from%20my%20agent
```

> 🔒 **Your private values** (never share them in a group, a screenshot or a public repo):
> - `TOKEN`: from BotFather
> - `CHAT_ID`: from getUpdates
>
> Token leaked? Send `/revoke` to @BotFather for a new one.

---
[⬅ All steps](../README.md)

