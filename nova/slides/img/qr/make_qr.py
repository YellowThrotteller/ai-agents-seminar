"""Regenerate the deck's QR codes. Edit qr_urls.json, then run:  ../../../.venv/bin/python make_qr.py"""
import json
from pathlib import Path
import qrcode
from PIL import Image, ImageDraw
HERE = Path(__file__).parent
cfg = json.loads((HERE / "qr_urls.json").read_text())
steps = ["01-telegram-bot", "02-connection-and-tool", "03-create-agent", "04-instructions", "05-set-parameters", "06-guardrails",
         "07-test-in-builder", "08-deploy-and-ids", "09-self-client-and-script", "10-run-and-schedule", "11-break-it"]
targets = {f"step-{i+1:02d}": f"{cfg['base']}/interview-alerter/steps/{s}.md" for i, s in enumerate(steps)}
targets.update({"kit": f"{cfg['base']}/interview-alerter", "repo": cfg["repo"], "linkedin": cfg["linkedin"], "feedback": cfg["feedback"]})
for name, url in targets.items():
    if "PENDING" in url:
        img = Image.new("RGB", (600, 600), "white"); d = ImageDraw.Draw(img)
        d.rectangle([20, 20, 580, 580], outline="#f59e0b", width=8); d.text((200, 285), "QR PENDING", fill="#b45309")
    else:
        q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=2); q.add_data(url); q.make(fit=True)
        img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    img.save(HERE / f"{name}.png"); print(name, "->", url)
