# Webhook Setup Guide

## 🔗 Endpoint Details

Your bot has two webhook routes:

- **GET `/webhook`** — For Meta's verification challenge (automatically verifies you own the endpoint)
- **POST `/webhook`** — For receiving incoming WhatsApp messages

## 📋 Complete Setup Steps

### Step 1: Deploy Your Bot
First, deploy your Flask app so it's accessible from the internet. You need a **public URL**.

Example public URLs:
- Deployed on Heroku: `https://your-app.herokuapp.com`
- Using ngrok for local testing: `https://abc123.ngrok.io`
- Any cloud server: `https://your-domain.com`

> **Important:** The URL must be HTTPS and accessible from Meta's servers.

### Step 2: Choose a Verify Token
Pick any random secure string for your `VERIFY_TOKEN`. This is **NOT** provided by Meta—you create it.

**Option A: Using ngrok (local testing)**
```bash
# Install ngrok: https://ngrok.com/download
ngrok http 5000
# You'll get a URL like: https://abc123.ngrok.io
```

**Option B: Deploy to cloud (production)**
- Heroku, AWS, DigitalOcean, Render, etc.

### Step 3: Configure in `.env`

Update your `.env` file:

```env
PHONE_NUMBER_ID=2108757103029593
VERIFY_TOKEN=JP2PY82C
```

(Use any random string you want for `VERIFY_TOKEN`, but remember it for the next step)

### Step 4: Set Up Webhook in Meta App Dashboard

1. Go to **[https://developers.facebook.com/apps](https://developers.facebook.com/apps)** → Your App
2. Select **WhatsApp** → **Configuration**
3. Click **Setup** (or edit existing webhook)
4. Enter:
   - **Callback URL:** `https://your-public-url/webhook`
   - **Verify Token:** `JP2PY82C` (must match your `.env` `VERIFY_TOKEN`)
5. Click **Verify and Save**

Meta will:
1. Send a GET request to your `/webhook` endpoint with `hub.verify_token=JP2PY82C`
2. Your bot checks if it matches `VERIFY_TOKEN` in `.env`
3. If it matches, your bot returns the challenge and verification succeeds ✅

### Step 5: Subscribe to Message Events

In the same webhook configuration page:
- Check the box for **`messages`** events
- Save

Now your bot will receive incoming WhatsApp messages via POST!

---

## 🧪 Test Your Webhook

### Using curl (replace with your real URL):
```bash
# Verify endpoint
curl "https://your-url/webhook?hub.mode=subscribe&hub.verify_token=JP2PY82C&hub.challenge=1234567890"

# Should return: 1234567890
```

### Using Python:
```python
import requests

# Test verification
resp = requests.get(
    "https://your-url/webhook",
    params={
        "hub.mode": "subscribe",
        "hub.verify_token": "JP2PY82C",
        "hub.challenge": "test123"
    }
)
print(resp.text)  # Should print: test123
```

---

## 🚀 Running Your Bot

### Development (local with ngrok):
```bash
# Terminal 1: Start ngrok
ngrok http 5000

# Terminal 2: Run Flask app
python app.py
```

### Production:
Deploy to Heroku, AWS, etc. and use your deployed URL in Meta Dashboard.

---

## 📝 How It Works

1. **Message arrives** → Meta sends POST to `/webhook`
2. Your bot parses the message in the `webhook()` function
3. Bot checks if it's a DM or group message
4. Handles accordingly (eligibility check, group activity tracking, etc.)
5. Sends response back via WhatsApp API

## ❓ Troubleshooting

| Issue | Solution |
|-------|----------|
| "Webhook verification failed" | Check that `VERIFY_TOKEN` in `.env` matches what you entered in Meta Dashboard |
| "Callback URL request failed" | Ensure your URL is HTTPS and publicly accessible |
| "Not receiving messages" | Check that `messages` is subscribed to in Meta Dashboard webhooks |
| Local testing (ngrok not working) | Restart ngrok and update the URL in Meta Dashboard |
