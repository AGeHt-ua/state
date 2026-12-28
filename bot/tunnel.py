"""HTTPS для сайту. SparkedHost дає лише http://IP:порт, а GitHub Pages працює через HTTPS,
тому бот відкриває безкоштовний тунель Cloudflare (адреса *.trycloudflare.com змінюється після перезапуску)
і повідомляє її ретранслятору — Cloudflare Worker з постійною адресою, до якого звертається сайт.

Повідомлення підписується ключем Ed25519, який бот створює сам (data/relay.key).
Worker знає лише відкритий ключ (GET /api/relay-key). У тому ж повідомленні бот передає relay_token(): з ним
ретранслятор пересилає запити, і бот відрізняє їх від прямих (api.client_ip). Вручну нічого вписувати не треба.
"""
import asyncio
import base64
import hmac
import logging
import platform
import re
import stat
import time
import urllib.request

import aiohttp
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import config

log = logging.getLogger("sova.tunnel")
BIN = config.DATA_DIR / "bin" / "cloudflared"
KEY = config.DATA_DIR / "relay.key"
URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{arch}"
current_url: str | None = None
_key: Ed25519PrivateKey | None = None
_proc: asyncio.subprocess.Process | None = None
_url_since = 0.0  # коли з'явилась поточна адреса тунелю

# Самоперевірка: сайт ходить до бота через ретранслятор → тунель. Буває, що Cloudflare видає адресу trycloudflare,
# яка так і не запрацює («Origin DNS error», 530) — тоді бот живий, а сайт мовчить, доки його не перезапустять.
# Раз на хвилину бот сам звертається до себе через ретранслятор; кілька провалів поспіль — новий тунель.
CHECK_EVERY = 60     # с між перевірками
CHECK_GRACE = 600    # с після появи нової адреси — Cloudflare інколи реєструє її 5–6 хв
CHECK_FAILS = 5      # провалів поспіль до перезапуску тунелю (разом ~15 хв від старту)


def signing_key() -> Ed25519PrivateKey:
    global _key
    if _key:
        return _key
    if KEY.exists():
        _key = Ed25519PrivateKey.from_private_bytes(KEY.read_bytes())
    else:
        _key = Ed25519PrivateKey.generate()
        KEY.write_bytes(_key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                           serialization.NoEncryption()))
    return _key


def public_key_b64() -> str:
    raw = signing_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def relay_token() -> str:
    """Ключ, за яким бот упізнає запити ретранслятора. Виводиться з приватного ключа, тож перезапуск його не змінює."""
    raw = signing_key().private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    return hmac.new(raw, b"sova relay token", "sha256").hexdigest()


def ensure_binary():
    if BIN.exists():
        return
    arch = "arm64" if platform.machine() in ("aarch64", "arm64") else "amd64"
    BIN.parent.mkdir(parents=True, exist_ok=True)
    log.info("Завантажую cloudflared (%s) з GitHub Cloudflare…", arch)
    tmp = BIN.with_suffix(".part")  # обірване завантаження не повинно лишити зламаний файл назавжди
    with urllib.request.urlopen(URL.format(arch=arch), timeout=120) as r, open(tmp, "wb") as f:  # без тайм-ауту потік міг зависнути назавжди
        while chunk := r.read(1 << 16):
            f.write(chunk)
    tmp.chmod(tmp.stat().st_mode | stat.S_IEXEC)
    tmp.replace(BIN)


async def announce(url: str, quiet: bool = False):
    relay = config.RELAY_URL
    if not relay:
        log.warning("RELAY_URL не задано — адреса тунелю: %s", url)
        return
    for attempt in range(20):
        if url != current_url:  # тунель уже перезапущено з новою адресою — стару не оголошуємо (інакше сайт вів би в нікуди)
            return
        ts, token = int(time.time()), relay_token()
        sig = base64.b64encode(signing_key().sign(f"{url}|{ts}|{token}".encode())).decode()
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(relay.rstrip("/") + "/__sova/upstream", json={"url": url, "ts": ts, "sig": sig, "token": token},
                                  timeout=aiohttp.ClientTimeout(total=15)) as r:
                    if r.status == 200:
                        if not quiet:
                            log.info("Ретранслятор %s → %s", relay, url)
                        return
                    log.warning("Ретранслятор відповів %s: %s", r.status, (await r.text())[:200])
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.warning("Ретранслятор недоступний: %s", e)
        await asyncio.sleep(min(60, 5 * (attempt + 1)))


async def heartbeat():
    """Раз на 10 хв повторно оголошує поточну адресу: якщо ретранслятор колись отримав застарілу — виправиться сам."""
    while True:
        await asyncio.sleep(600)
        try:
            if current_url:
                await announce(current_url, quiet=True)
        except Exception as e:
            log.warning("Повторне оголошення тунелю: %s", e)


async def _reachable() -> tuple[bool, str]:
    """Чи відповідає бот через ретранслятор (той самий шлях, яким іде сайт)."""
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(config.RELAY_URL.rstrip("/") + "/api/health", timeout=aiohttp.ClientTimeout(total=20)) as r:
                if r.status == 200:
                    try:
                        return bool((await r.json(content_type=None)).get("ok")), "200"
                    except ValueError:
                        return False, "200, але не відповідь бота"
                return False, str(r.status)
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        return False, type(e).__name__


async def run_named():
    """Постійний тунель: адреса не змінюється, DNS уже є — після перезапуску бот на зв'язку за секунди.
    Токен передається через змінну середовища (не видно в списку процесів)."""
    global current_url, _proc, _url_since
    import os
    asyncio.create_task(heartbeat())
    log.info("Відкритий ключ ретранслятора: %s", public_key_b64())
    url = "https://" + config.TUNNEL_HOST.removeprefix("https://").strip("/")
    while True:
        try:
            await asyncio.to_thread(ensure_binary)
            proc = _proc = await asyncio.create_subprocess_exec(
                str(BIN), "tunnel", "--no-autoupdate", "run",
                env={**os.environ, "TUNNEL_TOKEN": config.TUNNEL_TOKEN},
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            async for line in proc.stderr:
                text = line.decode(errors="ignore")
                if "Registered tunnel connection" in text and current_url != url:
                    current_url, _url_since = url, time.time()
                    log.info("Постійний тунель: %s", url)
                    asyncio.create_task(announce(url))
                elif " ERR " in text and "token" in text.lower():
                    log.warning("Постійний тунель: %s", text.strip()[:200])
            await proc.wait()
            log.warning("cloudflared (постійний тунель) завершився (код %s), перезапуск за 10 с", proc.returncode)
        except Exception:
            log.exception("Постійний тунель не запустився")
        current_url = _proc = None
        await asyncio.sleep(10)


async def watchdog():
    fails = 0
    while True:
        await asyncio.sleep(CHECK_EVERY)
        try:
            if not config.RELAY_URL or not current_url or not _proc or time.time() - _url_since < CHECK_GRACE:
                fails = 0
                continue
            ok, why = await _reachable()
            if ok:
                if fails:
                    log.info("Тунель знову відповідає через ретранслятор")
                fails = 0
                continue
            fails += 1
            log.warning("Тунель не відповідає через ретранслятор (%s), спроба %s/%s", why, fails, CHECK_FAILS)
            if fails >= CHECK_FAILS and _proc and _proc.returncode is None:
                log.warning("Тунель %s не працює %s хв — відкриваю новий", current_url, fails * CHECK_EVERY // 60)
                fails = 0
                _proc.terminate()  # run() побачить завершення cloudflared і підніме тунель з новою адресою
        except Exception as e:
            log.warning("Самоперевірка тунелю: %s", e)


async def run():
    global current_url, _proc, _url_since
    if config.TUNNEL != "1":
        return
    if config.TUNNEL_TOKEN and config.TUNNEL_HOST:
        return await run_named()
    asyncio.create_task(heartbeat())
    asyncio.create_task(watchdog())
    log.info("Відкритий ключ ретранслятора: %s", public_key_b64())
    while True:
        try:
            await asyncio.to_thread(ensure_binary)
            proc = _proc = await asyncio.create_subprocess_exec(
                str(BIN), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{config.API_PORT}",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            async for line in proc.stderr:
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line.decode(errors="ignore"))
                if m and m.group(0) != current_url:
                    current_url = m.group(0)
                    _url_since = time.time()
                    log.info("Тунель: %s", current_url)
                    asyncio.create_task(announce(current_url))
            await proc.wait()
            log.warning("cloudflared завершився (код %s), перезапуск за 10 с", proc.returncode)
        except Exception:
            log.exception("Тунель не запустився")
        current_url = _proc = None
        await asyncio.sleep(10)
