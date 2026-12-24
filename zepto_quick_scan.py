#!/usr/bin/env python3
"""
⚡ Zepto Deals Watchlist & Telegram Alert Bot
---------------------------------------------
- Monitors Blockbuster Top Picks (1 page) + 10 curated main subcategories via
  POST /lms/api/v2/get_page (SUBCATEGORY) — avoids the broken /search endpoint.
- Watchlist rules:
  * Blockbuster Top Picks: >= 50% OFF (or <= ₹5), 1 page
  * Staples (Atta, Dals & Pulses, Oil, Rice & More): > 50% OFF (or <= ₹5)
  * Tea & Coffee: > 50% OFF, except Green Tea > 85% OFF (or <= ₹5)
  * Sweets & Snacks (Indian Mithai, Pastries & Cakes, Chips & Crisps, Namkeens): > 69% OFF (or <= ₹5)
- Persistent Playwright daemon mode (`--loop`) keeps ONE headless Chrome context
  alive across hourly cycles (recycled every 24h) so checks take seconds instead of
  cold-launching Chrome every run. Also supports single-shot runs & `--test` dry run.
- Matches installed Chrome UA, caches serviceable store IDs (`store_cache.json`),
  logs real HTTP statuses / Retry-After via Playwright listeners, stops cleanly on 429,
  writes JSON atomically, and commits Telegram alert state per delivered chunk.
"""

import os
import sys
import html
import json
import time
import random
import asyncio
import argparse
import traceback
from pathlib import Path
from datetime import datetime

import requests
from playwright.async_api import async_playwright

# ==================== CONFIGURATION & SAFE LOGGING ====================

BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / 'zepto_scan.log'
STATE_FILE = BASE_DIR / 'deals_state.json'
LATEST_RESULTS_FILE = BASE_DIR / 'latest_deals.json'
STORE_CACHE_FILE = BASE_DIR / 'store_cache.json'

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass


def log(msg: str):
    """Safe logger that writes timestamps to zepto_scan.log and prints to stdout if available."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{ts}] {msg}"
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(formatted + '\n')
    except Exception:
        pass

    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except Exception:
            pass


def load_dotenv():
    """Load key-value pairs from .env; non-empty values take precedence over existing env vars."""
    env_file = BASE_DIR / '.env'
    if env_file.exists():
        with open(env_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, val = line.split('=', 1)
                    key = key.strip()
                    val = val.strip().strip("'").strip('"')
                    if val or key not in os.environ:
                        os.environ[key] = val


load_dotenv()

# Scan parameters
BOT_PAUSED = os.getenv('BOT_PAUSED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')
PAGES_PER_BLOCKBUSTER = max(1, int(os.getenv('PAGES_PER_BLOCKBUSTER', 1)))
PAGES_PER_SUBCATEGORY = max(1, int(os.getenv('PAGES_PER_SUBCATEGORY', 2)))
MIN_DISCOUNT_PERCENT = int(os.getenv('MIN_DISCOUNT_PERCENT', 50))
STORE_LINK_TEXT = os.getenv('STORE_LINK_TEXT', 'Buy on Zepto ⚡️').strip()
STORE_CACHE_TTL_SECONDS = int(os.getenv('STORE_CACHE_TTL_SECONDS', 12 * 3600))
BROWSER_RECYCLE_SECONDS = int(os.getenv('BROWSER_RECYCLE_SECONDS', 24 * 3600))
SUBCAT_DELAY_MIN_SEC = float(os.getenv('SUBCAT_DELAY_MIN_SEC', 2.0))
SUBCAT_DELAY_MAX_SEC = float(os.getenv('SUBCAT_DELAY_MAX_SEC', 3.0))

# Delivery coordinates (defaults to Central Bengaluru fallback if unset)
USER_LATITUDE = float(os.getenv('USER_LATITUDE', 12.9716))
USER_LONGITUDE = float(os.getenv('USER_LONGITUDE', 77.5946))
INCLUDE_SECONDARY_STORES = os.getenv('INCLUDE_SECONDARY_STORES', 'true').strip().lower() in ('1', 'true', 'yes', 'on')

# Telegram Bot Credentials with fallbacks
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
TELEGRAM_CHAT_ID = (
    os.getenv('TELEGRAM_CHAT_ID') or
    os.getenv('TELEGRAM_USER_ID') or
    os.getenv('USER_ID') or
    ''
).strip()

APP_VERSION = '18.3.12'
FALLBACK_STORE_ID = 'c48dd700-4314-4cc1-bffa-e1344e0298dc'

COMPATIBLE_COMPONENTS = (
    'EXTERNAL_COUPONS,BUNDLE,MULTI_SELLER_ENABLED,ROLLUPS,SCHEDULED_DELIVERY,'
    'HOMEPAGE_V2,NEW_ETA_BANNER,VERTICAL_FEED_PRODUCT_GRID,AUTOSUGGESTION_PAGE_ENABLED,'
    'AUTOSUGGESTION_PIP,AUTOSUGGESTION_AD_PIP,BOTTOM_NAV_FULL_ICON,COUPON_WIDGET_CART_REVAMP,'
    'DELIVERY_UPSELLING_WIDGET,MARKETPLACE_CATEGORY_GRID,NO_PLATFORM_CHECK_ENABLED_V2,'
    'SUPER_SAVER:1,SUPERSTORE_V1,PROMO_CASH:0,24X7_ENABLED_V1,TABBED_CAROUSEL_V2,HP_V4_FEED,'
    'WIDGET_BASED_ETA,PC_REVAMP_1,NO_COST_EMI_V1,PRE_SEARCH,ITEMISATION_ENABLED,ZEPTO_PASS:5,'
    'BACHAT_FOR_ALL,SAMPLING_UPSELL_CAMPAIGN,DISCOUNTED_ADDONS_ENABLED,UPSELL_COUPON_SS:0,'
    'ENABLE_FLOATING_CART_BUTTON,FASHION_REVAMP,WIDGET_RESTRUCTURE,MULTITAB_V2,'
    'NEW_ROLLUPS_ENABLED,RERANKING_QCL_RELATED_PRODUCTS,PLP_ON_SEARCH,PAAN_BANNER_WIDGETIZED,'
    'ROLLUPS_UOM,DYNAMIC_FILTERS,PHARMA_ENABLED,AUTOSUGGESTION_RECIPE_PIP,SEARCH_FILTERS_V1,'
    'QUERY_DESCRIPTION_WIDGET,MEDS_WITH_SIMILAR_SALT_WIDGET,SEARCH_RELOOK,FILTER_ATTRIBUTES,'
    'LMS_BROWSE,SEARCH_PRODUCT_GRID_V2,L3_UNDERSTANDING_LAYOUT,NEW_BILL_INFO,'
    'RE_PROMISE_ETA_ORDER_SCREEN_ENABLED,MANUALLY_APPLIED_DELIVERY_FEE_RECEIVABLE,'
    'MARKETPLACE_REPLACEMENT,CART_REDESIGN_ENABLED,SHIPMENT_WIDGETIZATION_ENABLED,'
    'GIFT_CARD,SCLP_ADD_MONEY,GIFTING_ENABLED,OFSE,SWAP_AND_SAVE_ON_CART,PRICING_CAMPAIGN_ID,'
    'TABBED_CAROUSEL_V3,CART_LMS:2,SIZE_EXCHANGE_ENABLED,SAMPLING_V3,HYBRID_CAMPAIGN,'
)

# Curated Watchlist (live Zepto category_id / subcategory_id UUIDs)
# - min_discount_gt: strict ">" check (e.g. 50 means > 50%, 69 means > 69%)
# - min_discount_ge: inclusive ">=" check (used for Blockbuster Top Picks)
# - green_tea_gt: stricter ">" threshold when product name mentions "green tea"
WATCHLIST = [
    {
        'label': 'Blockbuster — Top Picks',
        'category_id': '19c50c75-5341-4617-8519-686ecb46bba6',
        'subcategory_id': 'f09d83f6-d14b-4402-a12a-a01c7c8738d0',
        'max_pages': PAGES_PER_BLOCKBUSTER,
        'min_discount_ge': MIN_DISCOUNT_PERCENT,
        'is_blockbuster': True,
    },
    # Staples (> 50% off)
    {
        'label': 'Atta',
        'category_id': '2f7190d0-7c40-458b-b450-9a1006db3d95',
        'subcategory_id': '15644eea-d781-4cdd-8d85-e63bd9706b96',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 50,
    },
    {
        'label': 'Dals & Pulses',
        'category_id': '2f7190d0-7c40-458b-b450-9a1006db3d95',
        'subcategory_id': '59c951bd-4cb4-4659-9467-1e72a8f972d9',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 50,
    },
    {
        'label': 'Oil',
        'category_id': '2f7190d0-7c40-458b-b450-9a1006db3d95',
        'subcategory_id': '2b5e863c-9497-46ae-a7e9-85f6ef7380da',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 50,
    },
    {
        'label': 'Rice & More',
        'category_id': '2f7190d0-7c40-458b-b450-9a1006db3d95',
        'subcategory_id': '9798b797-0db0-4b04-b198-31b0a5849318',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 50,
    },
    # Tea & Coffee (> 50% off, Green Tea > 85% off)
    {
        'label': 'Tea',
        'category_id': 'd7e98d87-6850-4cf9-a37c-e4fa34ae302c',
        'subcategory_id': '3c1856d3-7dd9-4657-8b14-4f47046c9369',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 50,
        'green_tea_gt': 85,
    },
    {
        'label': 'Coffee',
        'category_id': 'd7e98d87-6850-4cf9-a37c-e4fa34ae302c',
        'subcategory_id': '0055bf0a-f578-4fa7-8b98-0c6e446bbe29',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 50,
        'green_tea_gt': 85,
    },
    # Sweets & Snacks (> 69% off)
    {
        'label': 'Indian Mithai',
        'category_id': 'adab2f81-7140-4fe9-b8cf-3d809f40e38a',
        'subcategory_id': 'b353a8f7-7dd6-4efe-954f-45bbddb6be5f',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 69,
    },
    {
        'label': 'Pastries & Cakes',
        'category_id': 'adab2f81-7140-4fe9-b8cf-3d809f40e38a',
        'subcategory_id': 'fce3a00a-4543-424a-a5af-73bbd2ce3f75',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 69,
    },
    {
        'label': 'Chips & Crisps',
        'category_id': 'd2c2a144-43cd-43e5-b308-92628fa68596',
        'subcategory_id': 'df4f5100-c02f-4906-83b8-ddb744081a7a',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 69,
    },
    {
        'label': 'Namkeens',
        'category_id': 'd2c2a144-43cd-43e5-b308-92628fa68596',
        'subcategory_id': 'bfd35e8f-39b8-483f-8e3a-b80231d614ce',
        'max_pages': PAGES_PER_SUBCATEGORY,
        'min_discount_gt': 69,
    },
]


# ==================== ATOMIC JSON & STATE MANAGEMENT ====================

def atomic_write_json(path: Path, data):
    """Write JSON atomically via temp file + os.replace so crashes never corrupt state."""
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, path)
    except Exception as e:
        log(f"[!] Warning saving {path.name}: {e}")
        try:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        except Exception:
            pass


def load_json(path: Path, default):
    if path.exists():
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            log(f"[!] Warning reading {path.name}: {e}")
    return default


def load_state() -> dict:
    data = load_json(STATE_FILE, {})
    return data if isinstance(data, dict) else {}


def save_state(state: dict):
    atomic_write_json(STATE_FILE, state)


def load_cached_store() -> dict:
    cache = load_json(STORE_CACHE_FILE, {})
    if not isinstance(cache, dict):
        return {}
    try:
        same_lat = abs(float(cache.get('latitude', 0)) - USER_LATITUDE) < 1e-4
        same_lon = abs(float(cache.get('longitude', 0)) - USER_LONGITUDE) < 1e-4
        same_sec = bool(cache.get('include_secondary', True)) == INCLUDE_SECONDARY_STORES
        age = time.time() - float(cache.get('updated_at', 0))
        if same_lat and same_lon and same_sec and age < STORE_CACHE_TTL_SECONDS and cache.get('store_id'):
            return cache
    except Exception:
        pass
    return {}


def save_cached_store(store_id: str, store_ids: str):
    atomic_write_json(STORE_CACHE_FILE, {
        'latitude': USER_LATITUDE,
        'longitude': USER_LONGITUDE,
        'include_secondary': INCLUDE_SECONDARY_STORES,
        'store_id': store_id,
        'store_ids': store_ids,
        'updated_at': time.time(),
    })


def item_matches_rule(item: dict, rule: dict) -> bool:
    """Apply per-subcategory discount rules and Green Tea > 85% override."""
    if item.get('outOfStock'):
        return False

    price = float(item.get('price', 999))
    discount = float(item.get('discount', 0))
    if price <= 5:
        return True

    lower_name = str(item.get('name', '')).lower()
    green_tea_gt = rule.get('green_tea_gt')
    if green_tea_gt is not None and ('green tea' in lower_name or 'greentea' in lower_name):
        return discount > float(green_tea_gt)

    if 'min_discount_gt' in rule:
        return discount > float(rule['min_discount_gt'])
    return discount >= float(rule.get('min_discount_ge', MIN_DISCOUNT_PERCENT))


# ==================== TELEGRAM NOTIFIER ====================

def escape_html(text: str, quote: bool = False) -> str:
    return html.escape(str(text), quote=quote)


def send_telegram_message(text: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': TELEGRAM_CHAT_ID,
        'text': text,
        'parse_mode': 'HTML',
        'disable_web_page_preview': True
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code == 200:
            return True
        elif resp.status_code == 401:
            log("[!] Telegram API error 401 Unauthorized: TELEGRAM_BOT_TOKEN in .env is invalid or expired.")
            return False
        else:
            log(f"[!] Telegram API error {resp.status_code}: {resp.text}")
            return False
    except Exception as e:
        log(f"[!] Telegram send failed: {e}")
        return False


def notify_deals(deals: list, item_ids: list) -> set:
    """
    Send deals to Telegram without images, packed into <=3800 char messages.
    Returns the set of item_ids whose Telegram message chunk succeeded.
    """
    if not deals:
        log("[i] No new deals to notify.")
        return set()

    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        log("\n[!] Telegram credentials not configured in .env!")
        log("    Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to your .env to receive notifications.")
        log(f"    {len(deals)} deals were saved to {LATEST_RESULTS_FILE.name} instead.\n")
        return set()

    log(f"[>] Sending {len(deals)} deals to Telegram...")
    safe_link_text = escape_html(STORE_LINK_TEXT)

    entries = []
    for item, item_id in zip(deals, item_ids):
        name = escape_html(item.get('name', 'Unknown Product'))
        price = item.get('price', 0)
        mrp = item.get('mrp', 0)
        discount = item.get('discount', 0)
        url = str(item.get('url', '') or '')

        block_lines = [
            f"🛍️ {name}",
            f"💰 ₹{price:.0f} (MRP: ₹{mrp:.0f}) || {int(discount)}% OFF"
        ]
        if url.startswith(('http://', 'https://')):
            block_lines.append(f'🔗 <a href="{escape_html(url, quote=True)}">{safe_link_text}</a>')
        entries.append((item_id, "\n".join(block_lines)))

    MAX_MSG_CHARS = 3800
    chunks = []
    current_msg = ""
    current_ids = []

    for item_id, block in entries:
        candidate = (current_msg + "\n\n" + block).strip() if current_msg else block
        if len(candidate) <= MAX_MSG_CHARS:
            current_msg = candidate
            current_ids.append(item_id)
        else:
            if current_msg:
                chunks.append((current_msg, current_ids))
            current_msg = block
            current_ids = [item_id]

    if current_msg:
        chunks.append((current_msg, current_ids))

    delivered_ids = set()
    total_msgs = len(chunks)
    for idx, (msg_text, chunk_ids) in enumerate(chunks, start=1):
        if send_telegram_message(msg_text):
            log(f"  ✔ Sent Telegram message {idx}/{total_msgs}")
            delivered_ids.update(chunk_ids)
        else:
            log(f"  ✖ Failed to send Telegram message {idx}/{total_msgs}")
        if idx < total_msgs:
            time.sleep(1.0)

    return delivered_ids


# ==================== BROWSER HELPERS & JS SCRIPTS ====================

def cleanup_stale_chrome_profile(profile_dir: Path):
    """Clean up stale Chrome lock files and orphaned headless chrome.exe processes for this profile."""
    if not profile_dir.exists():
        return

    try:
        if sys.platform == 'win32':
            import subprocess
            tl = subprocess.run(
                ['tasklist', '/fi', 'imagename eq chrome.exe', '/fo', 'csv', '/nh'],
                capture_output=True, text=True, timeout=10
            )
            if 'chrome.exe' in tl.stdout.lower():
                norm_path = str(profile_dir).replace('/', '\\').lower()
                ps_cmd = (
                    f"Get-CimInstance Win32_Process -Filter \"Name = 'chrome.exe'\" | "
                    f"Where-Object {{ $_.CommandLine -like '*{norm_path}*' }} | "
                    f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
                )
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd],
                               capture_output=True, timeout=20)
    except Exception as e:
        log(f"[!] Warning checking orphaned chrome processes: {e}")

    for fname in ('SingletonLock', 'SingletonCookie', 'SingletonSocket', 'lockfile'):
        lock_path = profile_dir / fname
        if lock_path.exists():
            for retry in range(3):
                try:
                    if lock_path.is_file() or lock_path.is_symlink():
                        lock_path.unlink(missing_ok=True)
                    log(f"  [i] Removed stale lock file: {fname}")
                    break
                except Exception as e:
                    if retry < 2:
                        time.sleep(0.8)
                    else:
                        log(f"  [!] Warning removing {fname}: {e}")


JS_COMMON_HELPERS = r"""
  function getCookie(name) {
    try {
      const prefix = name + "=";
      const ca = document.cookie.split(';');
      for (let i = 0; i < ca.length; i++) {
        let c = ca[i].trim();
        if (c.indexOf(prefix) === 0) return decodeURIComponent(c.substring(prefix.length));
      }
    } catch (e) {}
    return '';
  }

  function findCsrfSecret() {
    const fromCookie = getCookie('csrfSecret') || getCookie('x-csrf-secret');
    if (fromCookie) return fromCookie;
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const val = localStorage.getItem(localStorage.key(i));
        if (!val) continue;
        const m = val.match(/"csrf[_-]?secret"\s*:\s*"([^"]+)"/i);
        if (m && m[1]) return m[1];
      }
    } catch (e) {}
    return '';
  }

  function resolveStoreFromEnv() {
    let primary = getCookie('store_id') || getCookie('storeId') || '';
    const allIds = [];
    if (primary && primary.length > 10) allIds.push(primary);
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const val = localStorage.getItem(localStorage.key(i));
        if (!val) continue;
        if (!primary) {
          const pm = val.match(/"(?:primaryStore|store|primaryStoreId|storeId|store_id)"\s*:\s*(?:\{[^}]*"storeId"\s*:\s*)?"([a-f0-9\-]{36})"/i);
          if (pm && pm[1]) {
            primary = pm[1];
            if (!allIds.includes(primary)) allIds.push(primary);
          }
        }
        const sm = val.match(/"secondaryStore(?:Ids)?"\s*:\s*(?:\[\s*"([a-f0-9\-]{36})"|\{[^}]*"storeId"\s*:\s*"([a-f0-9\-]{36})")/i);
        const secId = sm && (sm[1] || sm[2]);
        if (secId && !allIds.includes(secId)) allIds.push(secId);
      }
    } catch (e) {}
    return { primary, allIds };
  }

  function slugify(text) {
    return (text || '').toString().toLowerCase().trim()
      .replace(/[\s\W-]+/g, '-')
      .replace(/^-+|-+$/g, '') || 'product';
  }

  function generateUUID() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = Math.random() * 16 | 0;
      return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  }

  async function sha256Hex(str) {
    const buffer = new TextEncoder().encode(str);
    const hashBuffer = await crypto.subtle.digest('SHA-256', buffer);
    return Array.from(new Uint8Array(hashBuffer)).map(b => b.toString(16).padStart(2, '0')).join('');
  }
"""

JS_RESOLVE_STORE_SCRIPT = r"""
async (args) => {
  const { latitude, longitude, appVersion, compatibleComponents, includeSecondary, fallbackStoreId } = args;
__COMMON_HELPERS__

  const envStore = resolveStoreFromEnv();
  let storeId = envStore.primary || fallbackStoreId;
  let storeIdsList = [storeId];

  const xsrfToken = getCookie('XSRF-TOKEN') || '';
  const csrfSecret = findCsrfSecret();
  const sessionId = getCookie('session_id') || generateUUID();
  const deviceId = getCookie('device_id') || getCookie('unique_browser_id') || generateUUID();

  try {
    const urlPath = '/lms/api/v2/get_page';
    const qs = `?latitude=${latitude}&longitude=${longitude}&page_type=HOME&version=v2&show_new_eta_banner=true&page_size=3&enforce_platform_type=DESKTOP`;
    const reqId = generateUUID();
    const paramStr = ['', deviceId, 'get', reqId, xsrfToken, urlPath].join('|');
    const signature = await sha256Hex(paramStr);
    const timezone = await sha256Hex(signature);
    const headers = {
      'accept': 'application/json, text/plain, */*',
      'app_sub_platform': 'WEB',
      'app_version': appVersion,
      'appversion': appVersion,
      'auth_from_cookie': 'true',
      'auth_revamp_flow': 'v2',
      'compatible_components': compatibleComponents,
      'marketplace_type': 'SUPER_SAVER',
      'platform': 'WEB',
      'source': 'DIRECT',
      'tenant': 'ZEPTO',
      'device_id': deviceId,
      'deviceid': deviceId,
      'session_id': sessionId,
      'sessionid': sessionId,
      'store_id': storeId,
      'storeid': storeId,
      'store_ids': storeIdsList.join(','),
      'request-signature': signature,
      'x-timezone': timezone,
      'request_id': reqId,
      'requestid': reqId,
      'x-without-bearer': 'true'
    };
    if (xsrfToken) headers['x-xsrf-token'] = xsrfToken;
    if (csrfSecret) headers['x-csrf-secret'] = csrfSecret;

    const res = await fetch('https://bff-gateway.zepto.com' + urlPath + qs, {
      method: 'GET',
      headers,
      credentials: 'include'
    });
    if (!res.ok) {
      return { ok: false, status: res.status, storeId, storeIds: storeIdsList.join(',') };
    }
    const j = await res.json();
    const ssr = j && j.storeServiceableResponse;
    if (ssr && ssr.storeId) {
      storeId = ssr.storeId;
      const sec = (includeSecondary && Array.isArray(ssr.secondaryStoreIds)) ? ssr.secondaryStoreIds : [];
      storeIdsList = [storeId, ...sec.filter(id => id && id !== storeId)];
      return { ok: true, status: res.status, storeId, storeIds: storeIdsList.join(',') };
    }
    return { ok: false, status: res.status, error: 'missing_storeServiceableResponse', storeId, storeIds: storeIdsList.join(',') };
  } catch (e) {
    return { ok: false, error: e.message || String(e), storeId, storeIds: storeIdsList.join(',') };
  }
}
""".replace("__COMMON_HELPERS__", JS_COMMON_HELPERS)

JS_SUBCATEGORY_SCRIPT = r"""
async (args) => {
  const { maxPages, latitude, longitude, categoryId, subcategoryId, storeId: argStoreId, storeIds: argStoreIds, appVersion, compatibleComponents, fallbackStoreId } = args || {};
__COMMON_HELPERS__

  const envStore = resolveStoreFromEnv();
  const storeId = argStoreId || envStore.primary || fallbackStoreId;
  const storeIds = argStoreIds || (envStore.allIds.length ? envStore.allIds.join(',') : storeId);
  const xsrfToken = getCookie('XSRF-TOKEN') || '';
  const csrfSecret = findCsrfSecret();
  const sessionId = getCookie('session_id') || generateUUID();
  const deviceId = getCookie('device_id') || getCookie('unique_browser_id') || generateUUID();
  const urlPath = '/lms/api/v2/get_page';

  let body = {
    page_type: 'SUBCATEGORY',
    version: 'v2',
    latitude: latitude || 12.9716,
    longitude: longitude || 77.5946,
    category_id: categoryId,
    subcategory_id: subcategoryId,
    page_size: 20,
    page_identifier: 'browse_category_product',
    filter_id: '0',
    subcategory_intent_id: '0',
    ads_end_range: 0,
    ads_start_range: 0,
    atlas_offset: 0,
    disable_tabs: true,
    eta_raining: false,
    infinite_feed_widget_id: 0,
    is_continuous_feed: true,
    last_widget_id: 0,
    oos_end_range: 0,
    oos_start_range: 0,
    page_number: 1
  };

  const products = [];
  const seenIds = new Set();
  let errorStatus = null;
  let retryAfter = null;
  let rawCount = 0;
  let pagesFetched = 0;
  const limitPages = Math.max(1, maxPages || 1);

  function parseProductNode(item, pageNum) {
    if (!item || typeof item !== 'object') return;
    const prod = item.product || (item.productResponse && item.productResponse.product) || (item.item && item.item.product) || item;
    const variant = item.productVariant || (item.productResponse && item.productResponse.productVariant) || (item.item && item.item.productVariant) || item;
    const realProd = (prod && prod.product) || prod;

    const rawMrp = (item.mrp ?? (variant && variant.mrp) ?? (prod && prod.mrp) ?? (realProd && realProd.mrp) ?? 0);
    const rawPrice = (
      item.discountedSellingPrice ?? item.sellingPrice ??
      (variant && (variant.discountedSellingPrice ?? variant.sellingPrice)) ??
      (prod && (prod.discountedSellingPrice ?? prod.sellingPrice)) ??
      (realProd && (realProd.discountedSellingPrice ?? realProd.sellingPrice)) ??
      rawMrp
    );
    const mrp = rawMrp / 100;
    const price = rawPrice / 100;
    if (price <= 0 || mrp <= 0) return;

    const id = (variant && variant.id) || item.id || (realProd && realProd.id) || (prod && prod.id);
    if (!id || seenIds.has(id)) return;

    const name = String((realProd && realProd.name) || (prod && prod.name) || item.name || '').trim();
    if (!name) return;
    seenIds.add(id);
    rawCount++;

    let discount = (item.discountPercent !== undefined && item.discountPercent !== null) ? item.discountPercent :
                   (variant && variant.discountPercent !== undefined && variant.discountPercent !== null) ? variant.discountPercent :
                   (prod && prod.discountPercent !== undefined && prod.discountPercent !== null) ? prod.discountPercent : null;
    if ((discount === null || discount === undefined) && mrp > price) {
      discount = Math.round(((mrp - price) / mrp) * 100);
    }
    discount = discount || 0;

    const isOOS = Boolean(
      item.outOfStock || (prod && prod.outOfStock) || (variant && variant.outOfStock) ||
      item.isOutOfStock || (prod && prod.isOutOfStock) ||
      (variant && variant.inventory && variant.inventory.quantity <= 0) ||
      (variant && variant.quantity === 0) ||
      item.availableQuantity === 0 || (prod && prod.availableQuantity === 0) ||
      (variant && variant.isActive === false) || item.isActive === false
    );

    const slug = (realProd && realProd.slug) || (prod && prod.slug) || slugify(name);
    const pvid = (variant && variant.id) || id || '';
    const url = pvid ? ('https://www.zepto.com/pn/' + slug + '/pvid/' + pvid) : ('https://www.zepto.com/pn/' + slug);

    products.push({
      id,
      name,
      mrp,
      price,
      discount,
      outOfStock: isOOS,
      url,
      page: pageNum
    });
  }

  function traverseWidgets(list, pageNum) {
    if (!Array.isArray(list)) return;
    for (const w of list) {
      if (!w) continue;
      const wName = String(w.widgetName || '');
      const wId = String(w.widgetId || '');
      if (wName.includes('CROSS_SELL') || wId.includes('CROSS_SELL')) continue;
      if (wId === 'TITLE_WIDGET' || wId === 'TOP_FILTERS_WIDGET') continue;

      const resolverItems = (w.data && w.data.resolver && w.data.resolver.data && Array.isArray(w.data.resolver.data.items))
        ? w.data.resolver.data.items
        : [];
      const directItems = (w.data && Array.isArray(w.data.items)) ? w.data.items :
                          (w.data && Array.isArray(w.data.products) ? w.data.products :
                          (Array.isArray(w.items) ? w.items :
                          (Array.isArray(w.products) ? w.products : [])));

      for (const item of [...resolverItems, ...directItems]) {
        if (!item) continue;
        if (item.productResponse) {
          parseProductNode(item.productResponse, pageNum);
        } else if (Array.isArray(item.items)) {
          for (const sub of item.items) {
            if (sub && sub.type === 'MEDIA_ITEM') continue;
            if (sub && sub.data && (sub.data.product || sub.data.sellingPrice || sub.data.productVariant)) {
              parseProductNode(sub.data, pageNum);
            }
          }
        } else if (item.product || item.productVariant || item.sellingPrice) {
          parseProductNode(item.data || item, pageNum);
        }
      }

      if (Array.isArray(w.widgets)) traverseWidgets(w.widgets, pageNum);
      if (w.data && Array.isArray(w.data.widgets)) traverseWidgets(w.data.widgets, pageNum);
    }
  }

  for (let page = 1; page <= limitPages; page++) {
    const requestId = generateUUID();
    const bodyStr = JSON.stringify(body);
    const signParams = {
      body: bodyStr,
      deviceId: deviceId,
      method: 'post',
      requestId: requestId,
      secret: xsrfToken,
      url: urlPath
    };
    const paramStr = Object.keys(signParams).sort().reduce((acc, k, idx) => acc + (idx === 0 ? '' : '|') + signParams[k], '');
    const signature = await sha256Hex(paramStr);
    const timezone = await sha256Hex(signature);

    const headers = {
      'accept': 'application/json, text/plain, */*',
      'content-type': 'application/json',
      'app_sub_platform': 'WEB',
      'app_version': appVersion,
      'appversion': appVersion,
      'auth_from_cookie': 'true',
      'auth_revamp_flow': 'v2',
      'compatible_components': compatibleComponents,
      'marketplace_type': 'SUPER_SAVER',
      'platform': 'WEB',
      'source': 'DIRECT',
      'tenant': 'ZEPTO',
      'device_id': deviceId,
      'deviceid': deviceId,
      'session_id': sessionId,
      'sessionid': sessionId,
      'store_id': storeId,
      'storeid': storeId,
      'store_ids': storeIds,
      'request-signature': signature,
      'x-timezone': timezone,
      'request_id': requestId,
      'requestid': requestId,
      'x-without-bearer': 'true'
    };
    if (xsrfToken) headers['x-xsrf-token'] = xsrfToken;
    if (csrfSecret) headers['x-csrf-secret'] = csrfSecret;

    let json;
    try {
      const res = await fetch('https://bff-gateway.zepto.com' + urlPath, {
        method: 'POST',
        headers,
        credentials: 'include',
        mode: 'cors',
        body: bodyStr
      });
      if (!res.ok) {
        errorStatus = res.status;
        retryAfter = res.headers.get('retry-after');
        break;
      }
      json = await res.json();
    } catch (e) {
      errorStatus = e.message || 'fetch_error';
      break;
    }

    pagesFetched++;
    const widgets = (json.pageLayout && json.pageLayout.widgets) || json.layout || [];
    traverseWidgets(widgets, page);

    const endOfPage = Boolean(json.endOfPage || (json.pageLayout && json.pageLayout.endOfPage));
    const nextParams = (json.pageLayout && json.pageLayout.nextPageParams) || json.nextPageParams;
    if (endOfPage || !nextParams || page >= limitPages) break;

    body = Object.assign({}, body, nextParams);
    await new Promise(r => setTimeout(r, 1200 + Math.random() * 500));
  }

  return { products, rawCount, pagesFetched, errorStatus, retryAfter };
}
""".replace("__COMMON_HELPERS__", JS_COMMON_HELPERS)


# ==================== PERSISTENT PLAYWRIGHT SESSION ====================

class ZeptoSession:
    """Manages a persistent headless Chrome context across daemon cycles."""

    def __init__(self, profile_dir: Path):
        self.profile_dir = profile_dir
        self._pw = None
        self.context = None
        self.page = None
        self.started_at = 0.0

    def needs_recycle(self) -> bool:
        if self.context is None or self.page is None or self.page.is_closed():
            return True
        return (time.time() - self.started_at) >= BROWSER_RECYCLE_SECONDS

    async def start(self) -> bool:
        await self.close()
        cleanup_stale_chrome_profile(self.profile_dir)

        log("🚀 Launching Headless Chrome session...")
        self._pw = await async_playwright().start()
        self.context = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            channel='chrome',
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--disable-gpu'
            ],
            viewport={'width': 1366, 'height': 768},
            geolocation={'latitude': USER_LATITUDE, 'longitude': USER_LONGITUDE},
            permissions=['geolocation']
        )
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()

        try:
            raw_ua = await self.page.evaluate("() => navigator.userAgent")
            real_ua = raw_ua.replace("HeadlessChrome/", "Chrome/")
            cdp = await self.context.new_cdp_session(self.page)
            await cdp.send("Network.setUserAgentOverride", {"userAgent": real_ua})
        except Exception as ue:
            log(f"  [!] Warning setting native Chrome UA: {ue}")

        def on_response(resp):
            if 'bff-gateway.zepto.com' in resp.url and resp.status >= 400:
                ra = resp.headers.get('retry-after')
                acao = resp.headers.get('access-control-allow-origin')
                log(f"  [NET] {resp.request.method} {resp.url.split('?')[0]} -> HTTP {resp.status} (retry-after={ra}, acao={acao})")

        def on_request_failed(req):
            if 'bff-gateway.zepto.com' in req.url:
                log(f"  [NET] FAILED {req.method} {req.url.split('?')[0]} ({req.failure})")

        self.page.on('response', on_response)
        self.page.on('requestfailed', on_request_failed)

        log("  [i] Navigating to zepto.com to acquire session & AWS WAF cookies...")
        for nav_attempt in range(2):
            try:
                await self.page.goto('https://www.zepto.com', wait_until='domcontentloaded', timeout=30000)
                if 'zepto.com' in self.page.url and 'chrome-error' not in self.page.url:
                    break
            except Exception as e:
                log(f"  [!] Navigation attempt {nav_attempt + 1} warning: {e}")
                if nav_attempt == 0:
                    await asyncio.sleep(3)

        if 'zepto.com' not in self.page.url or 'chrome-error' in self.page.url:
            log(f"  ✖ Failed to load zepto.com cleanly (url={self.page.url}).")
            await self.close()
            return False

        cookie_ready = False
        for i in range(12):
            await self.page.wait_for_timeout(1000)
            try:
                names = {c['name'] for c in await self.context.cookies()}
                if 'XSRF-TOKEN' in names or 'csrfSecret' in names:
                    cookie_ready = True
                    log(f"  ✔ Zepto session cookies ready (after {i + 1}s).")
                    break
            except Exception:
                continue

        if not cookie_ready:
            log("  ⚠ Session cookies not detected after 12s; continuing with fallback headers.")

        try:
            await self.page.wait_for_load_state('load', timeout=8000)
        except Exception:
            pass
        await asyncio.sleep(2.0)

        self.started_at = time.time()
        return True

    async def ensure_ready(self) -> bool:
        if self.needs_recycle():
            return await self.start()
        return True

    async def resolve_store_ids(self) -> tuple:
        cached = load_cached_store()
        if cached:
            sid = cached['store_id']
            sids = cached.get('store_ids') or sid
            log(f"  ✔ Using cached store: {sid} (store_ids: {sids})")
            return sid, sids

        log("  [i] Store cache miss/expired; resolving serviceable store ID...")
        for attempt in range(2):
            try:
                res = await self.page.evaluate(JS_RESOLVE_STORE_SCRIPT, {
                    'latitude': USER_LATITUDE,
                    'longitude': USER_LONGITUDE,
                    'appVersion': APP_VERSION,
                    'compatibleComponents': COMPATIBLE_COMPONENTS,
                    'includeSecondary': INCLUDE_SECONDARY_STORES,
                    'fallbackStoreId': FALLBACK_STORE_ID
                })
                if isinstance(res, dict) and res.get('storeId'):
                    sid = res['storeId']
                    sids = res.get('storeIds') or sid
                    if res.get('ok'):
                        save_cached_store(sid, sids)
                        log(f"  ✔ Resolved & cached store: {sid} (store_ids: {sids})")
                    else:
                        log(f"  ⚠ Store resolve degraded ({res.get('status') or res.get('error')}); using {sids} without caching.")
                    return sid, sids
            except Exception as e:
                if attempt == 0:
                    await asyncio.sleep(2.5)
                else:
                    log(f"  [!] Store resolve failed ({e}); using fallback store.")
        return FALLBACK_STORE_ID, FALLBACK_STORE_ID

    async def scan_watchlist(self) -> tuple:
        """
        Scan Blockbuster Top Picks + all configured main subcategories sequentially.
        Returns (deals_list, scan_succeeded_bool, hit_rate_limit_bool).
        """
        if not await self.ensure_ready():
            return [], False, False

        store_id, store_ids = await self.resolve_store_ids()
        all_deals = []
        seen_keys = set()
        any_pages_fetched = 0
        hit_rate_limit = False

        log(f"\nScanning watchlist ({len(WATCHLIST)} entries, gentle sequential pacing)...")
        for idx, rule in enumerate(WATCHLIST, start=1):
            label = rule['label']
            max_pages = rule.get('max_pages', PAGES_PER_SUBCATEGORY)
            result = {}

            for attempt in range(2):
                try:
                    result = await self.page.evaluate(JS_SUBCATEGORY_SCRIPT, {
                        'maxPages': max_pages,
                        'latitude': USER_LATITUDE,
                        'longitude': USER_LONGITUDE,
                        'categoryId': rule['category_id'],
                        'subcategoryId': rule['subcategory_id'],
                        'storeId': store_id,
                        'storeIds': store_ids,
                        'appVersion': APP_VERSION,
                        'compatibleComponents': COMPATIBLE_COMPONENTS,
                        'fallbackStoreId': FALLBACK_STORE_ID
                    })
                    break
                except Exception as e:
                    if attempt == 0 and 'Execution context was destroyed' in str(e):
                        log(f"  [!] Page navigated during eval on \"{label}\"; retrying once...")
                        await asyncio.sleep(2.5)
                        continue
                    log(f"  ✖ Error fetching \"{label}\": {e}")
                    result = {'errorStatus': str(e), 'pagesFetched': 0, 'products': [], 'rawCount': 0}
                    break

            if not isinstance(result, dict):
                log(f"  [{idx:02d}/{len(WATCHLIST):02d}] {label}: empty response")
                continue

            products = result.get('products', [])
            raw_count = result.get('rawCount', 0)
            pages_fetched = result.get('pagesFetched', 0)
            err_status = result.get('errorStatus')
            retry_after = result.get('retryAfter')
            any_pages_fetched += pages_fetched

            in_stock = [it for it in products if not it.get('outOfStock')]
            top_discounts = sorted((it.get('discount', 0) for it in in_stock), reverse=True)[:5]

            matched_count = 0
            for item in in_stock:
                if item_matches_rule(item, rule):
                    dedup_key = str(item.get('id') or item.get('url') or item['name'])
                    if dedup_key not in seen_keys:
                        seen_keys.add(dedup_key)
                        item['category'] = label
                        if rule.get('is_blockbuster'):
                            item['is_blockbuster'] = True
                        all_deals.append(item)
                        matched_count += 1

            status_note = ""
            if err_status:
                extra = f", retry-after={retry_after}" if retry_after else ""
                status_note = f" [ERR: {err_status}{extra}]"
            log(f"  [{idx:02d}/{len(WATCHLIST):02d}] {label}: {pages_fetched}p, {raw_count} raw, {len(in_stock)} in-stock, top={top_discounts}, matches={matched_count}{status_note}")

            if err_status == 429 or (isinstance(err_status, str) and '429' in err_status):
                hit_rate_limit = True
                log("  ⚠ Rate limit (429) hit; stopping remaining watchlist entries cleanly.")
                break

            if idx < len(WATCHLIST):
                await asyncio.sleep(random.uniform(SUBCAT_DELAY_MIN_SEC, SUBCAT_DELAY_MAX_SEC))

        return all_deals, (any_pages_fetched > 0), hit_rate_limit

    async def close(self):
        if self.context:
            try:
                await self.context.close()
            except Exception as ce:
                log(f"[!] Warning closing browser context: {ce}")
        self.context = None
        self.page = None
        if self._pw:
            try:
                await self._pw.stop()
            except Exception:
                pass
        self._pw = None


# ==================== DEDUP & DISPATCH ====================

def process_and_notify(deals: list, scan_ok: bool, start_time: datetime, is_test: bool = False):
    if not scan_ok:
        log(f"⚠ Scan did not succeed; preserving previous {LATEST_RESULTS_FILE.name} and {STATE_FILE.name}.")
        duration = (datetime.now() - start_time).total_seconds()
        log(f"✨ Run ended unsuccessfully in {duration:.1f}s.")
        return

    deals.sort(key=lambda x: (-x.get('discount', 0), x.get('price', 0)))
    atomic_write_json(LATEST_RESULTS_FILE, deals)
    log(f"✔ Saved {len(deals)} matching deals to {LATEST_RESULTS_FILE.name}")

    state = load_state()
    today_str = datetime.now().strftime("%Y-%m-%d")
    now_ts = datetime.now().timestamp()

    fresh_deals = []
    fresh_ids = []
    pending_alert_updates = {}
    silent_updates = {}

    for item in deals:
        item_id = str(item.get('id') or item.get('url') or item['name'])
        price = float(item['price'])
        existing = state.get(item_id)
        should_alert = False

        if not existing:
            should_alert = True
            pending_alert_updates[item_id] = {
                'name': item['name'],
                'price': price,
                'mrp': item['mrp'],
                'discount': item['discount'],
                'category': item.get('category'),
                'url': item.get('url'),
                'first_alerted_date': today_str,
                'last_alerted_date': today_str,
                'last_alerted_ts': now_ts,
                'consecutive_days_same_price': 1,
                'muted_until_ts': 0.0
            }
        else:
            old_price = float(existing.get('price', price))

            if price < old_price:
                should_alert = True
                updated = dict(existing)
                updated.update({
                    'name': item['name'],
                    'price': price,
                    'mrp': item['mrp'],
                    'discount': item['discount'],
                    'category': item.get('category'),
                    'url': item.get('url'),
                    'last_alerted_date': today_str,
                    'last_alerted_ts': now_ts,
                    'consecutive_days_same_price': 1,
                    'muted_until_ts': 0.0
                })
                pending_alert_updates[item_id] = updated
            elif price > old_price:
                # Price increased: silently update stored price without alerting or breaking any active mute
                updated = dict(existing)
                updated.update({
                    'price': price,
                    'mrp': item['mrp'],
                    'discount': item['discount']
                })
                silent_updates[item_id] = updated
            else:
                muted_until = float(existing.get('muted_until_ts', 0.0))
                consecutive_days = int(existing.get('consecutive_days_same_price', 1))

                if muted_until > 0 and now_ts >= muted_until:
                    consecutive_days = 0
                    muted_until = 0.0

                updated = dict(existing)
                updated['muted_until_ts'] = muted_until
                updated['consecutive_days_same_price'] = consecutive_days

                if now_ts < muted_until or existing.get('last_alerted_date') == today_str:
                    silent_updates[item_id] = updated
                elif consecutive_days < 2:
                    should_alert = True
                    updated.update({
                        'last_alerted_date': today_str,
                        'last_alerted_ts': now_ts,
                        'consecutive_days_same_price': consecutive_days + 1
                    })
                    pending_alert_updates[item_id] = updated
                else:
                    updated['muted_until_ts'] = now_ts + (15 * 86400)
                    log(f"  [i] Muting \"{item['name'][:30]}\" for 15 days (alerted 2 consecutive days at same price).")
                    silent_updates[item_id] = updated

        if should_alert:
            fresh_deals.append(item)
            fresh_ids.append(item_id)

    log(f"✔ {len(fresh_deals)} deals ready for Telegram alert (after dedup/daily/15-day filters).")

    state.update(silent_updates)
    if is_test:
        log("[i] --test mode: skipping Telegram send and alert-state commit.")
    elif fresh_deals:
        delivered_ids = notify_deals(fresh_deals, fresh_ids)
        for item_id in delivered_ids:
            if item_id in pending_alert_updates:
                state[item_id] = pending_alert_updates[item_id]
        failed_count = len(fresh_ids) - len(delivered_ids)
        if failed_count > 0:
            log(f"⚠ {failed_count} deal(s) failed Telegram send and will retry next run.")

    cutoff_time = now_ts - (30 * 86400)
    cleaned_state = {
        k: v for k, v in state.items()
        if v.get('last_alerted_ts', 0) >= cutoff_time or v.get('muted_until_ts', 0) > now_ts
    }
    save_state(cleaned_state)
    log("✔ State updated and saved atomically.")

    duration = (datetime.now() - start_time).total_seconds()
    log(f"✨ Run completed in {duration:.1f}s.")


# ==================== RUNNERS ====================

async def async_run_once(batch: str = 'ALL', is_test: bool = False):
    if BOT_PAUSED:
        log("\n[i] Zepto Deals Bot is PAUSED (BOT_PAUSED=true in .env). Skipping scan.")
        return

    start_time = datetime.now()
    log(f"\n[{start_time.strftime('%Y-%m-%d %H:%M:%S')}] Starting Zepto watchlist scan (arg={batch})...")
    session = ZeptoSession(BASE_DIR / 'chrome_profile')
    try:
        try:
            deals, scan_ok, _ = await asyncio.wait_for(session.scan_watchlist(), timeout=240)
        except asyncio.TimeoutError:
            log("[!] Error: scan_watchlist timed out after 240 seconds.")
            deals, scan_ok = [], False
        except Exception as e:
            log(f"[!] Error during scan: {e}")
            deals, scan_ok = [], False
        process_and_notify(deals, scan_ok, start_time, is_test=is_test)
    finally:
        await session.close()


async def async_run_loop(interval_seconds: int = 3600):
    log("\n==================================================")
    log("🕒 Zepto Deals Persistent Daemon Started")
    log(f"   Watchlist: {len(WATCHLIST)} entries | Interval: Every {interval_seconds // 60} min ({interval_seconds}s)")
    log(f"   Browser recycle: Every {BROWSER_RECYCLE_SECONDS // 3600}h")
    log("==================================================")

    session = ZeptoSession(BASE_DIR / 'chrome_profile')
    try:
        while True:
            if BOT_PAUSED:
                log("[i] Bot is paused (BOT_PAUSED=true). Sleeping...")
            else:
                start_time = datetime.now()
                log(f"\n[{start_time.strftime('%Y-%m-%d %H:%M:%S')}] Daemon cycle started...")
                hit_rl = False
                try:
                    deals, scan_ok, hit_rl = await asyncio.wait_for(session.scan_watchlist(), timeout=240)
                except asyncio.TimeoutError:
                    log("[!] Cycle timed out after 240s; recycling browser before next run.")
                    deals, scan_ok = [], False
                    await session.close()
                except Exception as e:
                    log(f"[!] Cycle error: {e}; recycling browser before next run.")
                    deals, scan_ok = [], False
                    await session.close()

                process_and_notify(deals, scan_ok, start_time, is_test=False)

                if hit_rl:
                    log("[i] Cooldown active after 429; waiting full interval before next cycle.")

            log(f"Sleeping {interval_seconds // 60} minutes until next cycle...")
            await asyncio.sleep(interval_seconds)
    except (KeyboardInterrupt, asyncio.CancelledError):
        log("\nDaemon stopped by user.")
    finally:
        await session.close()


def main():
    try:
        parser = argparse.ArgumentParser(description="Zepto Deals Watchlist Telegram Bot (Headless)")
        # Keep --batch accepted for backward compatibility with existing scheduled tasks
        parser.add_argument('--batch', default='ALL', help="Legacy option (bot scans full curated watchlist)")
        parser.add_argument('--test', action='store_true', help="Dry-run scan without sending Telegram alerts")
        parser.add_argument('--loop', action='store_true', help="Run persistent Playwright daemon continuously")
        parser.add_argument('--interval', type=int, default=3600, help="Interval in seconds for --loop (default: 3600)")
        args = parser.parse_args()

        if args.loop:
            asyncio.run(async_run_loop(interval_seconds=args.interval))
        else:
            asyncio.run(async_run_once(batch=args.batch, is_test=args.test))
    except BaseException as e:
        if isinstance(e, SystemExit) and e.code == 0:
            return
        log(f"\n[FATAL CRASH] Top-level crash caught:\n{traceback.format_exc()}")
        raise


if __name__ == '__main__':
    main()
