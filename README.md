# ⚡ Zepto Deals Tracker & Automated Telegram Bot

[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Userscript](https://img.shields.io/badge/Userscript-Tampermonkey%20%2F%20Violentmonkey-purple.svg)](https://raw.githubusercontent.com/jairaj26/zepto-deals/main/zepto_deals.user.js)
[![Bookmarklet](https://img.shields.io/badge/Bookmarklet-1--Click%20Drag-orange.svg)](https://jairaj26.github.io/zepto-deals/)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)

An open-source toolkit and headless background automation to discover, track, and alert on deep discount deals (**≥ 50% OFF**, **flash ₹1–₹5 items**, and **Quick Scan ≤ ₹100**) on **Zepto**.

Includes two powerful ways to track deals:
1. **🤖 Automated Headless Telegram Bot** (`zepto_quick_scan.py`): Runs locally via Playwright (supports both single-shot and a fast persistent `--loop` daemon). Monitors **Blockbuster Deals — Top Picks** plus 10 curated main subcategories using `POST /lms/api/v2/get_page`, enforces custom discount thresholds, deduplicates deals, and sends instant Telegram alerts.
2. **🌐 Interactive Browser Userscript & Bookmarklet** (`zepto_deals.user.js`): Browse live inventory, sort by discount, filter subcategories, and search products directly on `zepto.com` with a 5-column product grid and CSV export.

> 🌐 **1-Click Web Installer**: [https://jairaj26.github.io/zepto-deals/](https://jairaj26.github.io/zepto-deals/)  
> Visit the portal to install the Userscript or drag the Bookmarklet to your browser bookmarks bar with a single click.

---

## 📑 Table of Contents
- [🤖 Part 1: Automated Headless Telegram Bot](#-part-1-automated-headless-telegram-bot)
  - [How It Works](#how-it-works)
  - [Prerequisites & Installation](#prerequisites--installation)
  - [Configuration (.env)](#configuration-env)
  - [Running the Bot](#running-the-bot)
  - [24/7 Windows Task Scheduler Setup](#247-windows-task-scheduler-setup)
  - [Smart Deduplication & Alerting Rules](#smart-deduplication--alerting-rules)
- [🌐 Part 2: Browser Userscript & Bookmarklet](#-part-2-browser-userscript--bookmarklet)
  - [Why Userscript / Bookmarklet?](#why-userscript--bookmarklet)
  - [Key Features](#key-features)
  - [Method 1: Automatic Userscript (Tampermonkey / Violentmonkey)](#method-1-automatic-userscript-tampermonkey--violentmonkey)
  - [Method 2: Browser Bookmarklet](#method-2-browser-bookmarklet)
  - [Method 3: Browser Console](#method-3-browser-console)
- [🔒 Privacy & Security](#-privacy--security)
- [📄 License](#-license)

---

## 🤖 Part 1: Automated Headless Telegram Bot

### How It Works
Zepto protects its endpoints with AWS WAF Bot Control. The scanner runs locally on your PC via Playwright:
* Uses a persistent browser profile (`chrome_profile/`), matching your installed Chrome version cleanly (no stale UA or `HeadlessChrome` leak).
* In **`--loop` daemon mode**, keeps **one** headless Chrome context alive across hourly cycles (recycled every 24h), cutting scan overhead from cold-launching every run down to seconds.
* Reads authentic session cookies (`XSRF-TOKEN`, `csrfSecret`, `device_id`, `session_id`) and caches your serviceable store IDs (`store_cache.json`, 12-hour TTL, including secondary stores by default to match Zepto web).
* **Curated `get_page` Watchlist** (avoids the blocked `/user-search-service/api/v3/search` endpoint):
  * **Blockbuster — Top Picks** (1 page): `≥ 50% OFF` (or `≤ ₹5`)
  * **Staples** (`Atta`, `Dals & Pulses`, `Oil`, `Rice & More`, 2 pages each): `> 50% OFF` (or `≤ ₹5`)
  * **Tea & Coffee** (2 pages each): `> 50% OFF`, except **Green Tea** must be `> 85% OFF` (or `≤ ₹5`)
  * **Sweets & Snacks** (`Indian Mithai`, `Pastries & Cakes`, `Chips & Crisps`, `Namkeens`, 2 pages each): `> 69% OFF` (or `≤ ₹5`)
* **Playwright Network Diagnostics & 429 Safety**: Logs real HTTP status codes, `Retry-After`, and CORS failure reasons, paces subcategories `2–3s` apart, and stops cleanly on `429`.
* Formats alerts concisely (product name, price/MRP, discount, link — no extra header line) and commits state per delivered Telegram chunk with atomic writes.

---

### Prerequisites & Installation

1. **Python 3.10+**: Ensure Python is installed and added to your system `PATH`.
2. **Install Python Dependencies**:
   ```bash
   pip install requests playwright
   playwright install chromium
   ```

---

### Configuration (.env)

Copy `.env.example` to `.env` and fill in your Telegram Bot credentials:
```bash
cp .env.example .env
```

Edit `.env`:
```ini
# Telegram Bot Credentials
TELEGRAM_BOT_TOKEN="123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ"
TELEGRAM_CHAT_ID="987654321"

# Watchlist Parameters
BOT_PAUSED=false
PAGES_PER_BLOCKBUSTER=1
PAGES_PER_SUBCATEGORY=2
MIN_DISCOUNT_PERCENT=50
SUBCAT_DELAY_MIN_SEC=2.0
SUBCAT_DELAY_MAX_SEC=3.0
INCLUDE_SECONDARY_STORES=true
STORE_CACHE_TTL_SECONDS=43200
BROWSER_RECYCLE_SECONDS=86400

# Link text on Telegram
STORE_LINK_TEXT=Buy on Zepto ⚡️

# Delivery Location Coordinates (Optional, defaults to Central Bengaluru)
USER_LATITUDE=12.9716
USER_LONGITUDE=77.5946
```

> **How to get Telegram Bot credentials:**
> 1. Message **[@BotFather](https://t.me/botfather)** on Telegram to create a new bot and copy your `TELEGRAM_BOT_TOKEN`.
> 2. Message **[@userinfobot](https://t.me/userinfobot)** or **[@raw_data_bot](https://t.me/raw_data_bot)** to get your numeric `TELEGRAM_CHAT_ID`.
> 3. Send `/start` to your newly created bot so it has permission to message you.

---

### Running the Bot

> **Important — Pick ONE automatic scheduling option (not both):**
> - **Windows Task Scheduler (`setup_task.bat`)**: Runs `zepto_quick_scan.py` automatically at **`:02` of every hour** in the background, even after reboots. If you use this, **do not** also run `--loop` (running both scans twice per hour and can fight over `chrome_profile/`).
> - **Persistent Daemon (`--loop`)**: Keeps one headless Chrome context alive across hourly cycles (faster per cycle, no cold launch), but only runs while the terminal process is open. Use this *instead of* Task Scheduler.

* **Run Once (Full Watchlist)**:
  ```bash
  python zepto_quick_scan.py
  ```

* **Dry-Run Test Mode (logs results, skips Telegram send & alert state update)**:
  ```bash
  python zepto_quick_scan.py --test
  ```

* **Run Persistent Daemon (Alternative to Task Scheduler — keeps one Chrome session alive)**:
  ```bash
  python zepto_quick_scan.py --loop --interval 3600
  ```

*(Legacy `--batch A` / `--batch B` flags are still accepted as no-ops so older scheduled tasks continue running cleanly.)*

---

### 24/7 Windows Task Scheduler Setup

To run the bot silently in the background once every hour (at `:02`) and automatically after PC reboots:

1. Right-click **`setup_task.bat`** and select **"Run as administrator"** (or double-click it and accept the UAC elevation prompt).
2. The installer removes the legacy dual-batch tasks (`ZeptoQuickScanBot_BatchA` / `ZeptoQuickScanBot_BatchB`) and registers a single hourly task:
   * **`ZeptoQuickScanBot`**: Runs once every hour at the **`:02` minute mark**.
   * **Battery & AC Support**: Executes reliably on both battery and AC power (prevents `0x800710e0` battery blocks).
   * **Missed Task Catch-up**: Runs missed scans automatically when your PC wakes from sleep (`StartWhenAvailable`).

**Useful Task Scheduler Commands:**
```cmd
:: Trigger an immediate run
schtasks /run /tn "ZeptoQuickScanBot"

:: Check status and next run time
schtasks /query /tn "ZeptoQuickScanBot*" /v /fo LIST

:: Delete scheduled task
schtasks /delete /tn "ZeptoQuickScanBot" /f
```

---

### Smart Deduplication & Alerting Rules

All deal tracking state is saved locally in `deals_state.json`:
* **Same-Day Deduplication**: If a product price is unchanged on the same calendar day, it is suppressed.
* **Price Drop Alert**: If a product drops in price, it alerts immediately, resets the mute counter, and un-mutes the product.
* **Price Increase Handling**: If the price increases, state updates silently without alerting or breaking an existing mute.
* **Daily Refresh**: Products remaining at the same price are alerted once per day for up to 2 consecutive days.
* **15-Day Long-Term Mute**: After being alerted on 2 consecutive days at the same price, an item is muted for 15 days so your Telegram feed stays fresh.
* **Zero Discard for Flash Deals**: ₹1–₹5 flash deals are always captured regardless of nominal MRP discount.

---

## 🌐 Part 2: Browser Userscript & Bookmarklet

### Why Userscript / Bookmarklet?
By running 100% client-side in your desktop or mobile browser:
1. **Zero WAF Challenges**: You browse with your domestic IP and natural browser fingerprint.
2. **Instant & Always Up-to-Date**: Your selected delivery address, pincode, store ID, and session cookies are automatically used.
3. **No Setup Hassle**: No servers or external tokens required.

---

### Key Features
- **🚀 Zero DOM Scraping**: Fetches directly via Zepto's Next.js RSC and BFF Gateway APIs with seeded parallel wave pagination (`WAVE_CONCURRENCY = 4`) and `429` early-stop.
- **🗂️ Keywords & Categories Tabs**:
  - **Keywords tab**: One-click API search buttons for 15 everyday staples/categories plus **🔥 Blockbuster Top Picks** in an 8 × 2 grid.
  - **Categories tab**: Browse **45+ live categories** (including `Blockbuster Deals`, `Kitchen & Dining`, `Electronics & Appliances`, `Home Needs`, `Beauty & Personal Care`, and more) with auto-collapse after fetching.
- **🛍️ Zepto-Style 5-Column Grid**: New tab displaying product cards with discount badges, MRP, selling price, and instant links.
- **📦 Stock & Availability Detection**: Accurately detects Out-of-Stock (OOS) items.
- **🔍 Real-Time Filters & Sorting**: Filter by search text, subcategory, minimum discount, max price, and availability; sort by discount, price, MRP, or name.
- **📥 CSV Export**: Export all visible filtered deals in 1 click (with formula-injection escaping).

---

### Method 1: Automatic Userscript (Tampermonkey / Violentmonkey)

1. Install [Violentmonkey](https://violentmonkey.github.io/) or [Tampermonkey](https://www.tampermonkey.net/) from your browser extension store.
2. Click this direct install link:  
   👉 **[Install Zepto Deals Userscript](https://raw.githubusercontent.com/jairaj26/zepto-deals/main/zepto_deals.user.js)**
3. Confirm installation in the extension prompt.
4. Visit [zepto.com](https://www.zepto.com) — a purple floating **⚡ Deals** button will appear in the bottom-right corner!

*Mobile Support:*
* **Android**: Works on Firefox Mobile or Microsoft Edge Mobile with Violentmonkey/Tampermonkey installed.
* **iOS**: Works on Safari using [Userscripts](https://apps.apple.com/app/userscripts/id1463298887) or [Stay](https://apps.apple.com/app/stay-for-safari/id1591620924).

---

### Method 2: Browser Bookmarklet

1. Make sure your bookmarks bar is visible (`Ctrl+Shift+B` or `Cmd+Shift+B`).
2. Visit the [Web Installer Page](https://jairaj26.github.io/zepto-deals/) and drag the green **"⚡ Zepto Deals"** button to your bookmarks bar.
3. *Alternatively*, create a bookmark manually and paste the encoded code from [`bookmarklet.txt`](./bookmarklet.txt).
4. While on [zepto.com](https://www.zepto.com), click the bookmark!

---

### Method 3: Browser Console

1. Open [zepto.com](https://www.zepto.com) in your browser.
2. Press `F12` (or right-click > **Inspect**) and go to the **Console** tab.
3. Copy the entire code from [`zepto-deals-bookmarklet.js`](./zepto-deals-bookmarklet.js), paste into the console, and hit **Enter**.

---

## 🔒 Privacy & Security

- **100% Client-Side**: All browser requests occur directly between your browser and Zepto's official endpoints.
- **Zero Data Collection**: No cookies, session headers, GPS coordinates, or personal credentials are sent to any third-party server.
- **Git Safety**: The included `.gitignore` protects `.env`, `chrome_profile/`, `deals_state.json`, `latest_deals.json`, `store_cache.json`, and scan logs from being tracked in version control.
- **Open Source**: Every line of code is completely transparent and inspectable in this repository.

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
