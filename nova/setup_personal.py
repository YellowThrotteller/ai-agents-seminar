"""Connect Nova to your mail and calendar. Run it yourself in a terminal:

    cd companion && .venv/bin/python setup_personal.py

Secrets go into your system's password store (macOS Keychain, Windows Credential Manager or Linux Secret
Service), under the name "nova-companion". Never in a file. Works on macOS, Windows and Linux.

GMAIL needs an App Password (your normal password will not work):
  1. Turn on 2-Step Verification: https://myaccount.google.com/security
  2. Create an App Password:     https://myaccount.google.com/apppasswords  (name it "Nova")
  3. Paste the 16 characters below.
  Also check that IMAP is enabled: Gmail > Settings > See all settings > Forwarding and POP/IMAP.

GOOGLE CALENDAR (optional, read-only):
  Google Calendar on the web > Settings > your calendar > Integrate calendar > "Secret address in iCal format".
  Anyone with that link can read your calendar, so keep it private.

To disconnect:  .venv/bin/python setup_personal.py --forget
"""
import getpass
import imaplib
import ssl
import sys
import urllib.request

import keyring

S = "nova-companion"

if "--forget" in sys.argv:
    for k in ("email", "app_password", "imap_host", "smtp_host", "ical_url", "ha_token"):
        try:
            keyring.delete_password(S, k)
        except Exception:
            pass
    print("Removed Nova's mail and calendar access from the Keychain.")
    sys.exit()

print(__doc__.split("GMAIL")[0].strip(), "\n")
addr = input("Your email address (blank to skip mail): ").strip()
if addr:
    pw = getpass.getpass("App Password (input hidden): ").replace(" ", "")
    imap, smtp = "imap.gmail.com", "smtp.gmail.com"
    if not addr.lower().endswith(("@gmail.com", "@googlemail.com")):
        imap = input("IMAP server (e.g. imap.zoho.in) [imap.gmail.com]: ").strip() or imap
        smtp = input("SMTP server (e.g. smtp.zoho.in) [smtp.gmail.com]: ").strip() or smtp
    try:
        m = imaplib.IMAP4_SSL(imap, 993, ssl_context=ssl.create_default_context())
        m.login(addr, pw)
        m.select("INBOX", readonly=True)
        n = len(m.search(None, "UNSEEN")[1][0].split())
        m.logout()
        for k, v in (("email", addr), ("app_password", pw), ("imap_host", imap), ("smtp_host", smtp)):
            keyring.set_password(S, k, v)
        print(f"✓ Mail connected. You have {n} unread emails.")
    except Exception as e:
        print(f"✗ Could not log in: {e}\n  Check the App Password and that IMAP is on. Nothing was saved.")

url = input("\nGoogle Calendar secret iCal address (blank to skip): ").strip()
if url:
    try:
        data = urllib.request.urlopen(url, timeout=30).read()
        assert b"BEGIN:VCALENDAR" in data
        keyring.set_password(S, "ical_url", url)
        print("✓ Calendar connected (read-only).")
    except Exception as e:
        print(f"✗ That address didn't return a calendar: {e}")
tok = input("\nHome Assistant long-lived access token, for gadgets (blank to skip): ").strip()
if tok:
    keyring.set_password(S, "ha_token", tok)
    print("✓ Home Assistant token saved. Set home_assistant_url and your gadget actions in config.toml.")
print("\nDone. Restart Nova to use it.")
