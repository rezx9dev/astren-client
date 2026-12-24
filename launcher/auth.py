"""Account management for Astren Client: Official (Microsoft OAuth2 Live & Azure PKCE) and Cracked (Offline)."""

from __future__ import annotations

import html
import hashlib
import hmac
import secrets
import http.server
import os
import threading
import time
import urllib.parse
import uuid
import webbrowser
from typing import Any, Callable

from .apis import HTTP_SESSION, USER_AGENT
from .config import ConfigStore
from .validators import validate_english_username


def _mll():
    import minecraft_launcher_lib as mll

    return mll


DEFAULT_LIVE_CLIENT_ID = "00000000402b5328"
LIVE_AUTHORIZE_URL = "https://login.live.com/oauth20_authorize.srf"
LIVE_DEVICE_CODE_URL = "https://login.live.com/oauth20_connect.srf"
LIVE_TOKEN_URL = "https://login.live.com/oauth20_token.srf"
LIVE_REDIRECT_URI = "https://login.live.com/oauth20_desktop.srf"
LIVE_SCOPE = "service::user.auth.xboxlive.com::MBI_SSL"

MS_DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
MS_TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
MS_SCOPE = "XboxLive.signin offline_access"

XBOX_XERR_MESSAGES = {
    2148916227: "This Xbox account is banned/suspended by Xbox Live.",
    2148916233: "This Microsoft account has no Xbox profile yet. Open xbox.com once to create a Gamertag, then retry.",
    2148916234: "This Microsoft account must accept Xbox Terms of Service at xbox.com first.",
    2148916235: "Xbox Live is unavailable in this Microsoft account's region.",
    2148916236: "Adult verification is required on xbox.com for this region.",
    2148916237: "Adult verification is required on xbox.com for this region.",
    2148916238: "This is a Child Microsoft account. An adult must add it to a Microsoft Family (family.microsoft.com).",
}


class _ReusableHTTPServer(http.server.HTTPServer):
    allow_reuse_address = True


def offline_uuid(username: str) -> str:
    """Compute standard Minecraft offline player UUID v3."""
    raw = hashlib.md5(f"OfflinePlayer:{username}".encode("utf-8")).digest()
    return str(uuid.UUID(bytes=raw, version=3))


def _resolve_oauth_config(config: ConfigStore, override: str = "") -> tuple[str, str]:
    """Return ('live', DEFAULT_LIVE_CLIENT_ID) by default, or ('azure', custom_id) if configured."""
    ov = (override or "").strip()
    if ov:
        if ov == DEFAULT_LIVE_CLIENT_ID:
            config.set("api_keys.microsoft_client_id", "")
            return "live", DEFAULT_LIVE_CLIENT_ID
        config.set("api_keys.microsoft_client_id", ov)
        return "azure", ov

    saved = (
        config.get("api_keys.microsoft_client_id", "")
        or os.environ.get("ASTREN_CLIENT_MS_ID", "")
        or os.environ.get("ASTREN_MS_CLIENT_ID", "")
    ).strip()
    if saved and saved != DEFAULT_LIVE_CLIENT_ID:
        return "azure", saved
    return "live", DEFAULT_LIVE_CLIENT_ID


def _extract_error_text(data: dict[str, Any], fallback: str) -> str:
    if not isinstance(data, dict):
        return fallback
    xerr = data.get("XErr")
    if xerr is not None:
        try:
            code = int(xerr)
            if code in XBOX_XERR_MESSAGES:
                return f"{XBOX_XERR_MESSAGES[code]} (XErr: {code})"
            return f"Xbox Live rejected sign-in (XErr: {code}): {data.get('Message') or fallback}"
        except (TypeError, ValueError):
            pass
    return str(data.get("error_description") or data.get("errorMessage") or data.get("Message") or data.get("error") or fallback)


def _authenticate_xbl(ms_access_token: str, auth_provider: str = "live") -> tuple[str, str]:
    """Exchange Microsoft OAuth token for Xbox Live token + userhash cleanly."""
    prefixes = ("t=", "", "d=") if auth_provider == "live" else ("d=", "t=")
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT}
    last_err = "Xbox Live authentication failed."
    for pref in prefixes:
        payload = {
            "Properties": {
                "AuthMethod": "RPS",
                "SiteName": "user.auth.xboxlive.com",
                "RpsTicket": f"{pref}{ms_access_token}",
            },
            "RelyingParty": "http://auth.xboxlive.com",
            "TokenType": "JWT",
        }
        resp = HTTP_SESSION.post("https://user.auth.xboxlive.com/user/authenticate", json=payload, headers=headers, timeout=15)
        try:
            data = resp.json()
        except Exception:
            data = {}
        if resp.ok and "Token" in data:
            xui = data.get("DisplayClaims", {}).get("xui", [])
            if xui and "uhs" in xui[0]:
                return data["Token"], xui[0]["uhs"]
        last_err = _extract_error_text(data, f"Xbox Live HTTP {resp.status_code}")
    raise ValueError(last_err)


def _complete_xbox_minecraft_auth(
    ms_access_token: str,
    ms_refresh_token: str,
    client_id: str,
    auth_provider: str = "live",
) -> dict[str, Any]:
    """Exchange a Microsoft OAuth token through Xbox Live -> XSTS -> Minecraft Services."""
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT}
    xbl_token, userhash = _authenticate_xbl(ms_access_token, auth_provider=auth_provider)

    xsts_resp = HTTP_SESSION.post(
        "https://xsts.auth.xboxlive.com/xsts/authorize",
        json={
            "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl_token]},
            "RelyingParty": "rp://api.minecraftservices.com/",
            "TokenType": "JWT",
        },
        headers=headers,
        timeout=15,
    )
    try:
        xsts = xsts_resp.json()
    except Exception:
        xsts = {}
    if not xsts_resp.ok or "Token" not in xsts:
        raise ValueError(_extract_error_text(xsts, f"XSTS authorization failed (HTTP {xsts_resp.status_code})."))
    xsts_token = xsts["Token"]

    mc_resp = HTTP_SESSION.post(
        "https://api.minecraftservices.com/authentication/login_with_xbox",
        json={"identityToken": f"XBL3.0 x={userhash};{xsts_token}"},
        headers=headers,
        timeout=15,
    )
    try:
        mc_auth = mc_resp.json()
    except Exception:
        mc_auth = {}
    if not mc_resp.ok or "access_token" not in mc_auth:
        if auth_provider == "azure" and mc_resp.status_code in (401, 403):
            raise ValueError(
                "This custom Azure Client ID is not approved for Minecraft Services API. "
                "Clear the Azure Client ID field to use built-in Microsoft Sign-In."
            )
        raise ValueError(_extract_error_text(mc_auth, f"Minecraft login_with_xbox failed (HTTP {mc_resp.status_code})."))

    mc_access_token = mc_auth["access_token"]
    prof_resp = HTTP_SESSION.get(
        "https://api.minecraftservices.com/minecraft/profile",
        headers={"Authorization": f"Bearer {mc_access_token}", "User-Agent": USER_AGENT},
        timeout=15,
    )
    try:
        profile = prof_resp.json()
    except Exception:
        profile = {}
    if profile.get("error") == "NOT_FOUND" or prof_resp.status_code == 404:
        try:
            ent_resp = HTTP_SESSION.get(
                "https://api.minecraftservices.com/entitlements/mcstore",
                headers={"Authorization": f"Bearer {mc_access_token}", "User-Agent": USER_AGENT},
                timeout=10,
            )
            ent_items = ent_resp.json().get("items", []) if ent_resp.ok else []
            if ent_items:
                raise ValueError(
                    "Minecraft Java license/Game Pass detected, but no Java username is set yet. "
                    "Set your Java profile name once at minecraft.net and try again."
                )
        except ValueError:
            raise
        except Exception:
            pass
        raise ValueError("This Microsoft account does not own Minecraft: Java Edition (or active Xbox Game Pass).")
    if not prof_resp.ok or "id" not in profile or "name" not in profile:
        raise ValueError(_extract_error_text(profile, f"Failed to fetch Minecraft profile (HTTP {prof_resp.status_code})."))

    skins = profile.get("skins", [])
    active_skin = next((s for s in skins if s.get("state") == "ACTIVE"), skins[0] if skins else None)

    return {
        "id": f"official:{profile['id']}",
        "type": "official",
        "auth_provider": auth_provider,
        "username": profile["name"],
        "uuid": profile["id"],
        "access_token": mc_access_token,
        "refresh_token": ms_refresh_token,
        "client_id": client_id,
        "official_skin_url": active_skin.get("url", "") if active_skin else "",
        "official_skin_variant": (active_skin.get("variant", "CLASSIC") if active_skin else "CLASSIC").lower(),
        "updated_at": int(time.time()),
    }


class AuthManager:
    """Manages official Microsoft and cracked offline accounts inside ConfigStore."""

    def __init__(self, config: ConfigStore) -> None:
        self._config = config
        self._pending_login: dict[str, Any] | None = None
        self._device_cancel = threading.Event()
        self._login_lock = threading.Lock()

    def list_accounts(self) -> list[dict[str, Any]]:
        return self._config.get("accounts", [])

    def get_active_account(self) -> dict[str, Any] | None:
        active_id = self._config.get("active_account_id")
        accounts = self.list_accounts()
        if active_id:
            for acc in accounts:
                if acc.get("id") == active_id:
                    return acc
        return accounts[0] if accounts else None

    def set_active_account(self, account_id: str) -> dict[str, Any]:
        accounts = self.list_accounts()
        target = next((a for a in accounts if a.get("id") == account_id), None)
        if not target:
            raise ValueError("Account not found")
        self._config.set("active_account_id", account_id)
        self._config.set("account_mode", target.get("type", "cracked"))
        if target.get("skin_id"):
            self._config.set("skins.selected_skin_id", target["skin_id"])
        return target

    def add_cracked_account(self, username: str) -> dict[str, Any]:
        clean = validate_english_username(username)
        accounts = self.list_accounts()
        acc_id = f"cracked:{clean.lower()}"
        existing = next((a for a in accounts if a.get("id") == acc_id), None)
        # Preserve old account identities to avoid silently changing saved worlds.
        player_uuid = existing.get("uuid") if existing and existing.get("uuid") else offline_uuid(clean)
        account = {
            "id": acc_id,
            "type": "cracked",
            "username": clean,
            "uuid": player_uuid,
            "access_token": "0",
            "refresh_token": "",
            "skin_id": existing.get("skin_id") if existing else None,
            "created_at": existing.get("created_at", int(time.time())) if existing else int(time.time()),
        }
        if existing:
            accounts = [account if a.get("id") == acc_id else a for a in accounts]
        else:
            accounts.append(account)

        self._config.set("accounts", accounts)
        self._config.set("active_account_id", acc_id)
        self._config.set("account_mode", "cracked")
        return account

    def remove_account(self, account_id: str) -> list[dict[str, Any]]:
        accounts = [a for a in self.list_accounts() if a.get("id") != account_id]
        self._config.set("accounts", accounts)
        if self._config.get("active_account_id") == account_id:
            next_acc = accounts[0] if accounts else None
            self._config.set("active_account_id", next_acc["id"] if next_acc else None)
            if next_acc:
                self._config.set("account_mode", next_acc.get("type", "cracked"))
        return accounts

    def _upsert_official_account(self, account: dict[str, Any]) -> dict[str, Any]:
        accounts = [a for a in self.list_accounts() if a.get("id") != account["id"]]
        accounts.append(account)
        self._config.set("accounts", accounts)
        self._config.set("active_account_id", account["id"])
        self._config.set("account_mode", "official")
        return account

    def _cancel_pending_login(self) -> None:
        with self._login_lock:
            pending = self._pending_login
            self._pending_login = None
        if not pending:
            return
        pending["event"].set()
        srv = pending.get("server")
        if srv is not None:
            try:
                srv.server_close()
            except Exception:
                pass

    def cancel_microsoft_login(self) -> dict[str, Any]:
        self._device_cancel.set()
        self._cancel_pending_login()
        return {"cancelled": True}

    def start_microsoft_device_login(
        self,
        client_id_override: str = "",
        on_complete: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        open_browser: bool = True,
    ) -> dict[str, Any]:
        """Start Microsoft OAuth 2.0 Device Code flow (built-in Live client or custom Azure client)."""
        auth_provider, client_id = _resolve_oauth_config(self._config, client_id_override)
        self._device_cancel.set()
        self._device_cancel = threading.Event()
        cancel_ev = self._device_cancel

        if auth_provider == "live":
            resp = HTTP_SESSION.post(
                LIVE_DEVICE_CODE_URL,
                data={"client_id": client_id, "scope": LIVE_SCOPE, "response_type": "device_code"},
                timeout=15,
            )
            token_url = LIVE_TOKEN_URL
        else:
            resp = HTTP_SESSION.post(
                MS_DEVICE_CODE_URL,
                data={"client_id": client_id, "scope": MS_SCOPE},
                timeout=15,
            )
            token_url = MS_TOKEN_URL

        data = resp.json()
        if not resp.ok or "device_code" not in data:
            raise ValueError(_extract_error_text(data, "Failed to request Microsoft device code."))

        device_code = data["device_code"]
        user_code = data["user_code"]
        verification_uri = data.get("verification_uri", "https://www.microsoft.com/link")
        interval = max(3, int(data.get("interval", 5)))
        expires_in = int(data.get("expires_in", 600))

        if open_browser:
            webbrowser.open(verification_uri)

        def poll() -> None:
            deadline = time.time() + expires_in
            while time.time() < deadline and not cancel_ev.is_set():
                time.sleep(interval)
                if cancel_ev.is_set():
                    return
                try:
                    tok_resp = HTTP_SESSION.post(
                        token_url,
                        data={
                            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                            "client_id": client_id,
                            "device_code": device_code,
                        },
                        timeout=15,
                    )
                    tok = tok_resp.json()
                    if "access_token" in tok:
                        account = _complete_xbox_minecraft_auth(
                            tok["access_token"],
                            tok.get("refresh_token", ""),
                            client_id,
                            auth_provider=auth_provider,
                        )
                        self._upsert_official_account(account)
                        if on_complete:
                            on_complete(account)
                        return
                    err = tok.get("error", "")
                    if err == "authorization_pending":
                        continue
                    if err == "slow_down":
                        time.sleep(2)
                        continue
                    raise ValueError(_extract_error_text(tok, "Microsoft login declined."))
                except Exception as exc:
                    if on_error and not cancel_ev.is_set():
                        on_error(str(exc))
                    return
            if not cancel_ev.is_set() and on_error:
                on_error("Device code expired before sign-in completed.")

        threading.Thread(target=poll, daemon=True).start()
        return {
            "user_code": user_code,
            "verification_uri": verification_uri,
            "expires_in": expires_in,
            "auth_provider": auth_provider,
            "message": data.get("message", ""),
        }

    def start_microsoft_login(self, client_id_override: str = "", open_browser: bool = True) -> dict[str, Any]:
        """Start interactive Microsoft OAuth login (built-in Live OAuth or custom Azure PKCE)."""
        self._cancel_pending_login()
        auth_provider, client_id = _resolve_oauth_config(self._config, client_id_override)
        event = threading.Event()
        result_holder: dict[str, Any] = {"done": False, "code": None, "error": None, "url": None}

        if auth_provider == "live":
            oauth_state = secrets.token_urlsafe(32)
            params = {
                "client_id": client_id,
                "response_type": "code",
                "state": oauth_state,
                "redirect_uri": LIVE_REDIRECT_URI,
                "scope": LIVE_SCOPE,
                "prompt": "select_account",
            }
            login_url = f"{LIVE_AUTHORIZE_URL}?{urllib.parse.urlencode(params)}"
            with self._login_lock:
                self._pending_login = {
                    "auth_provider": "live",
                    "client_id": client_id,
                    "redirect_uri": LIVE_REDIRECT_URI,
                    "state": oauth_state,
                    "code_verifier": None,
                    "event": event,
                    "result": result_holder,
                    "server": None,
                }
            if open_browser:
                webbrowser.open(login_url)
            return {"login_url": login_url, "redirect_uri": LIVE_REDIRECT_URI, "auth_provider": "live"}

        redirect_uri = self._config.get("api_keys.microsoft_redirect_uri", "http://127.0.0.1:28465/callback")
        login_url, state, code_verifier = _mll().microsoft_account.get_secure_login_data(client_id, redirect_uri)

        parsed = urllib.parse.urlparse(redirect_uri)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 28465
        if parsed.scheme != "http" or host not in ("127.0.0.1", "localhost") or not parsed.path:
            raise ValueError("Microsoft redirect must be a localhost HTTP URL with a callback path.")

        class CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed_req = urllib.parse.urlparse(self.path)
                if parsed_req.path == "/favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                    return
                qs = urllib.parse.parse_qs(parsed_req.query)
                supplied_state = qs.get("state", [""])[0]
                if parsed_req.path != parsed.path or not hmac.compare_digest(str(supplied_state), str(state)):
                    self.send_response(400)
                    self.end_headers()
                    return
                if "code" not in qs and "error" not in qs and "error_description" not in qs:
                    self.send_response(204)
                    self.end_headers()
                    return

                full_url = f"http://{host}:{port}{self.path}"
                if "code" in qs:
                    result_holder["code"] = qs["code"][0]
                    result_holder["url"] = full_url
                    body = (
                        "<html><body style='background:#050508;color:#f8fafc;font-family:sans-serif;"
                        "display:flex;align-items:center;justify-content:center;height:100vh'>"
                        "<div style='text-align:center'><h2>Login Successful</h2>"
                        "<p>You can close this browser tab and return to Astren Client.</p></div>"
                        "</body></html>"
                    )
                    self.send_response(200)
                else:
                    raw_err = qs.get("error_description", qs.get("error", ["Authorization cancelled"]))[0]
                    result_holder["error"] = raw_err
                    body = (
                        "<html><body style='background:#050508;color:#ef4444;font-family:sans-serif;"
                        "display:flex;align-items:center;justify-content:center;height:100vh'>"
                        f"<div><h2>Login Failed</h2><p>{html.escape(raw_err)}</p></div></body></html>"
                    )
                    self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))
                result_holder["done"] = True
                event.set()

            def log_message(self, format: str, *args: Any) -> None:
                return

        server = _ReusableHTTPServer((host, port), CallbackHandler)
        server.timeout = 2.0

        def serve_once() -> None:
            deadline = time.monotonic() + 180.0
            try:
                while not event.is_set() and time.monotonic() < deadline:
                    server.handle_request()
            except Exception:
                pass
            finally:
                try:
                    server.server_close()
                except Exception:
                    pass

        threading.Thread(target=serve_once, daemon=True).start()

        with self._login_lock:
            self._pending_login = {
                "auth_provider": "azure",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "code_verifier": code_verifier,
                "event": event,
                "result": result_holder,
                "server": server,
            }

        if open_browser:
            webbrowser.open(login_url)
        return {"login_url": login_url, "redirect_uri": redirect_uri, "auth_provider": "azure"}

    def finish_microsoft_login(self, manual_redirect_url: str = "", timeout_sec: int = 180) -> dict[str, Any]:
        """Complete pending Microsoft OAuth login from redirect URL or callback server."""
        with self._login_lock:
            pending = self._pending_login
        if not pending:
            raise ValueError("No pending Microsoft login session.")

        auth_provider = pending.get("auth_provider", "live")
        code: str | None = None

        if manual_redirect_url.strip():
            raw_url = manual_redirect_url.strip()
            parsed = urllib.parse.urlparse(raw_url)
            expected = urllib.parse.urlparse(pending["redirect_uri"])
            if (parsed.scheme, parsed.hostname, parsed.port, parsed.path) != (expected.scheme, expected.hostname, expected.port, expected.path):
                raise ValueError("Microsoft sign-in redirect URL does not match the expected callback.")
            qs = urllib.parse.parse_qs(parsed.query)
            supplied_state = qs.get("state", [""])[0]
            expected_state = str(pending.get("state") or "")
            if not expected_state or not hmac.compare_digest(str(supplied_state), expected_state):
                raise ValueError("Microsoft sign-in state is missing or invalid; restart sign-in.")
            if "error" in qs or "error_description" in qs:
                err_msg = qs.get("error_description", qs.get("error", ["Authorization denied"]))[0]
                pending["result"]["error"] = err_msg
                pending["event"].set()
                raise ValueError(err_msg)
            code = qs.get("code", [None])[0]
            pending["result"]["code"] = code
            pending["event"].set()
        else:
            ok = pending["event"].wait(timeout=timeout_sec)
            if not ok:
                raise TimeoutError("Microsoft login timed out waiting for sign-in redirect.")
            if pending["result"].get("error"):
                raise ValueError(pending["result"]["error"])
            code = pending["result"].get("code")

        if not code:
            raise ValueError("Could not extract authorization code from redirect URL.")

        if auth_provider == "live":
            tok_resp = HTTP_SESSION.post(
                LIVE_TOKEN_URL,
                data={
                    "client_id": pending["client_id"],
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": pending["redirect_uri"],
                },
                timeout=15,
            )
        else:
            tok_resp = HTTP_SESSION.post(
                MS_TOKEN_URL,
                data={
                    "client_id": pending["client_id"],
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": pending["redirect_uri"],
                    "code_verifier": pending["code_verifier"],
                },
                timeout=15,
            )

        tok = tok_resp.json()
        if not tok_resp.ok or "access_token" not in tok:
            raise ValueError(_extract_error_text(tok, f"Token exchange failed (HTTP {tok_resp.status_code})."))

        account = _complete_xbox_minecraft_auth(
            tok["access_token"],
            tok.get("refresh_token", ""),
            pending["client_id"],
            auth_provider=auth_provider,
        )
        self._upsert_official_account(account)

        with self._login_lock:
            self._pending_login = None
        return account

    def refresh_official_account(self, account_id: str) -> dict[str, Any]:
        """Force-refresh an official Microsoft account's Minecraft token and profile."""
        accounts = self.list_accounts()
        acc = next((a for a in accounts if a.get("id") == account_id and a.get("type") == "official"), None)
        if not acc:
            raise ValueError("Official account not found.")

        refresh_token = acc.get("refresh_token", "")
        if not refresh_token:
            raise ValueError("No refresh token stored; please sign in again.")

        auth_provider = acc.get("auth_provider") or (
            "live" if acc.get("client_id", "") in ("", DEFAULT_LIVE_CLIENT_ID) else "azure"
        )
        client_id = acc.get("client_id") or DEFAULT_LIVE_CLIENT_ID

        if auth_provider == "live":
            tok_resp = HTTP_SESSION.post(
                LIVE_TOKEN_URL,
                data={
                    "client_id": client_id,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                    "scope": LIVE_SCOPE,
                },
                timeout=15,
            )
        else:
            tok_resp = HTTP_SESSION.post(
                MS_TOKEN_URL,
                data={
                    "client_id": client_id,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                    "scope": MS_SCOPE,
                },
                timeout=15,
            )

        tok = tok_resp.json()
        if not tok_resp.ok or "access_token" not in tok:
            raise ValueError(_extract_error_text(tok, f"Refresh token expired (HTTP {tok_resp.status_code}); please sign in again."))

        updated = _complete_xbox_minecraft_auth(
            tok["access_token"],
            tok.get("refresh_token", refresh_token),
            client_id,
            auth_provider=auth_provider,
        )
        return self._upsert_official_account(updated)

    def link_official_by_mc_token(self, mc_access_token: str) -> dict[str, Any]:
        """Verify an official Minecraft Services access token via Mojang API and link the account."""
        clean_tok = (mc_access_token or "").strip()
        if clean_tok.lower().startswith("bearer "):
            clean_tok = clean_tok[7:].strip()
        if len(clean_tok) < 20:
            raise ValueError("Invalid Minecraft access token.")

        prof_resp = HTTP_SESSION.get(
            "https://api.minecraftservices.com/minecraft/profile",
            headers={"Authorization": f"Bearer {clean_tok}", "User-Agent": USER_AGENT},
            timeout=15,
        )
        try:
            profile = prof_resp.json()
        except Exception:
            profile = {}
        if not prof_resp.ok or "id" not in profile or "name" not in profile:
            msg = _extract_error_text(profile, f"Token rejected by Minecraft Services API (HTTP {prof_resp.status_code}).")
            raise ValueError(msg)

        skins = profile.get("skins", [])
        active_skin = next((s for s in skins if s.get("state") == "ACTIVE"), skins[0] if skins else None)

        account = {
            "id": f"official:{profile['id']}",
            "type": "official",
            "auth_provider": "token",
            "username": profile["name"],
            "uuid": profile["id"],
            "access_token": clean_tok,
            "refresh_token": "",
            "client_id": "",
            "official_skin_url": active_skin.get("url", "") if active_skin else "",
            "official_skin_variant": (active_skin.get("variant", "CLASSIC") if active_skin else "CLASSIC").lower(),
            "updated_at": int(time.time()),
        }
        return self._upsert_official_account(account)

    def get_launch_credentials(self) -> dict[str, str]:
        """Return valid (username, uuid, token) for launching Minecraft, refreshing official tokens if needed."""
        acc = self.get_active_account()
        if not acc:
            raise ValueError("No active account selected. Add a Cracked or Microsoft account first.")

        if acc.get("type") == "cracked":
            return {
                "username": acc["username"],
                "uuid": acc["uuid"],
                "token": "0",
                "userType": "legacy",
            }

        refresh_token = acc.get("refresh_token", "")
        if refresh_token and (time.time() - acc.get("updated_at", 0) > 21600):
            try:
                acc = self.refresh_official_account(acc["id"])
            except ValueError as exc:
                msg = str(exc).lower()
                if any(k in msg for k in ("expired", "invalid_grant", "revoked", "re-link")):
                    raise ValueError("Microsoft session expired. Please re-link your Microsoft account.") from exc
                raise RuntimeError(f"Could not refresh Microsoft session: {exc}") from exc
            except Exception as exc:
                raise RuntimeError("Could not refresh Microsoft session. Check your connection and try again.") from exc

        return {
            "username": acc["username"],
            "uuid": acc["uuid"],
            "token": acc["access_token"],
            "userType": "msa",
        }
