import asyncio
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
import discord
from discord import ButtonStyle, Interaction, app_commands
from discord.ext import commands
from discord.ui import Button, Modal, Select, TextInput, View
from dotenv import load_dotenv

# --- CONFIGURAÇÃO ---
load_dotenv()
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
DISCLOUD_TOKEN = os.getenv("DISCLOUD_TOKEN")

if not DISCORD_TOKEN or not DISCLOUD_TOKEN:
    print("❌ ERRO: Tokens não definidos no .env")
    exit()

API_BASE_URL = "https://api.discloud.app/v2"

# --- CORES E EMOJIS ---
C_GREEN = 0x50F862
C_RED = 0xE74C3C
C_BLUE = 0x3498DB
C_GOLD = 0xF1C40F
C_DARK = 0x2B2D31
C_PURPLE = 0x9B59B6

E_ONLINE = "🟢"
E_OFFLINE = "🔴"
E_CPU = "<:cpu:1446905260659445831>"
E_RAM = "<:memoriaram:1445901548638048489>"
E_SSD = "<:ssd:1446905262324846764>"
E_NET = "🌐"
E_LOADING = "⏳"
E_SUCCESS = "✅"
E_ERROR = "❌"
E_MODS = "🛡️"
E_INFO = "ℹ️"
E_PLAN = "💎"
E_WARN = "⚠️"
E_HOME = "🏠"
E_UPLOAD = "🚀"

# --- CARGOS VÁLIDOS DE EQUIPE NA DISCLOUD API V2 ---
VALID_TEAM_ROLES = [
    discord.SelectOption(
        label="Admin",
        value="admin",
        description="Gerenciamento completo de apps, configurações e membros",
        emoji="🛡️",
    ),
    discord.SelectOption(
        label="Developer",
        value="developer",
        description="Controle, logs, commit e manutenção das aplicações",
        emoji="🛠️",
    ),
    discord.SelectOption(
        label="Viewer",
        value="viewer",
        description="Acesso somente leitura para status e logs",
        emoji="👁️",
    ),
]


# --- EXCEÇÃO E MODELOS DA DISCLOUD API V2 ---

class DiscloudAPIError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class APIResponse:
    status: str
    message: str
    status_code: int = 200
    logs: Optional[str] = None
    data: Any = None


@dataclass
class UserInfo:
    id: str
    username: str
    plan: str
    using_ram: int
    total_ram: int
    plan_data_end: Optional[str] = None
    avatar: Optional[str] = None
    locale: Optional[str] = None
    apps: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UserInfo":
        return cls(
            id=str(data.get("userID", "Desconhecido")),
            username=str(data.get("username", "")),
            plan=str(data.get("plan", "Free")),
            using_ram=int(data.get("ramUsedMb") or 0),
            total_ram=int(data.get("totalRamMb") or 0),
            plan_data_end=data.get("planDataEnd"),
            avatar=data.get("avatar"),
            locale=data.get("locale"),
            apps=[str(a) for a in (data.get("apps") or [])],
        )


@dataclass
class ApplicationInfo:
    id: str
    name: str
    avatarURL: Optional[str] = None
    type: int = 0
    online: bool = False
    ramKilled: bool = False
    exitCode: int = 0
    ram: int = 0
    mainFile: str = "?"
    lang: str = "?"
    autoDeployGit: str = "no"
    autoRestart: bool = False
    apts: List[str] = field(default_factory=list)
    addedTimestamp: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ApplicationInfo":
        raw_apts = data.get("apts")
        apts_list = raw_apts if isinstance(raw_apts, list) else []
        return cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "Sem Nome")),
            avatarURL=data.get("avatarURL"),
            type=int(data.get("type", 0)) if data.get("type") is not None else 0,
            online=bool(data.get("online", False)),
            ramKilled=bool(data.get("ramKilled", False)),
            exitCode=int(data.get("exitCode", 0)) if data.get("exitCode") is not None else 0,
            ram=int(data.get("ram", 0)) if data.get("ram") is not None else 0,
            mainFile=str(data.get("mainFile") or "?"),
            lang=str(data.get("lang") or "?"),
            autoDeployGit=str(data.get("autoDeployGit") or "no"),
            autoRestart=bool(data.get("autoRestart", False)),
            apts=apts_list,
            addedTimestamp=data.get("addedTimestamp"),
        )


@dataclass
class AppStatus:
    id: str
    status: str
    cpu: str
    memory_using: str
    memory_available: str
    ssd: str
    net_down: str
    net_up: str
    last_restart: str
    started_at: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppStatus":
        memory_raw = str(data.get("memory") or "0MB/0MB")
        if "/" in memory_raw:
            using, available = memory_raw.split("/", 1)
        else:
            using, available = memory_raw, "0MB"

        net_io = data.get("netIO") or {}
        return cls(
            id=str(data.get("id", "")),
            status=str(data.get("container") or "Offline"),
            cpu=str(data.get("cpu") or "0.00%"),
            memory_using=using.strip(),
            memory_available=available.strip(),
            ssd=str(data.get("ssd") or "0B"),
            net_down=str(net_io.get("down") or "0B"),
            net_up=str(net_io.get("up") or "0B"),
            last_restart=str(data.get("last_restart") or "Indisponível"),
            started_at=data.get("startedAt"),
        )


@dataclass
class AppLogs:
    id: str
    small: str
    big: str
    url: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppLogs":
        terminal = data.get("terminal") or {}
        big_logs = str(terminal.get("big") or "")
        small_logs = str(terminal.get("small") or big_logs)
        raw_url = terminal.get("url")
        normalized_url = None
        if isinstance(raw_url, str) and raw_url.strip():
            clean_url = raw_url.strip()
            if clean_url.startswith(("http://", "https://")):
                normalized_url = clean_url
            else:
                normalized_url = f"https://{clean_url}"

        return cls(
            id=str(data.get("id", "")),
            small=small_logs,
            big=big_logs,
            url=normalized_url,
        )


@dataclass
class AppBackup:
    id: str
    url: str
    status: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppBackup":
        return cls(
            id=str(data.get("id", "")),
            url=str(data.get("url") or ""),
            status=data.get("status"),
        )


@dataclass
class TeamMember:
    id: str
    role: str
    username: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TeamMember":
        return cls(
            id=str(data.get("userID", "")),
            role=str(data.get("role", "viewer")),
            username=data.get("username"),
        )


# --- CLIENTE NATIVO DISCLOUD API V2 ---

class DiscloudAPI:
    def __init__(self, token: str):
        self.token = token
        self._session: Optional[aiohttp.ClientSession] = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={
                    "api-token": self.token,
                    "Accept": "*/*",
                },
                timeout=aiohttp.ClientTimeout(total=30),
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[Dict[str, Any]] = None,
        form_data: Optional[aiohttp.FormData] = None,
        timeout_seconds: Optional[int] = None,
        raise_on_error: bool = True,
    ) -> Tuple[int, Dict[str, Any]]:
        session = await self._get_session()
        url = f"{API_BASE_URL}{path}"
        req_timeout = (
            aiohttp.ClientTimeout(total=timeout_seconds)
            if timeout_seconds is not None
            else None
        )

        kwargs: Dict[str, Any] = {}
        if json_body is not None:
            kwargs["json"] = json_body
        if form_data is not None:
            kwargs["data"] = form_data
        if req_timeout is not None:
            kwargs["timeout"] = req_timeout

        async with session.request(method, url, **kwargs) as response:
            raw_text = await response.text()
            try:
                payload = await response.json(content_type=None)
                if not isinstance(payload, dict):
                    payload = {"message": str(payload)}
            except Exception:
                payload = {
                    "status": "error",
                    "message": raw_text or f"HTTP {response.status}",
                }

            api_status = str(payload.get("status", "")).lower()
            if response.status >= 400 or api_status == "error":
                print(
                    f"[DiscloudAPI] {method} {path} -> HTTP {response.status} | {raw_text[:300]}"
                )
                if raise_on_error:
                    err_msg = payload.get("message") or f"Erro HTTP {response.status}"
                    raise DiscloudAPIError(err_msg, status_code=response.status)

            return response.status, payload

    async def _lifecycle_action(
        self,
        app_id: str,
        action: str,
        default_msg: str,
    ) -> APIResponse:
        path = f"/app/{app_id}/{action}"
        code, payload = await self._request(
            "PUT",
            path,
            json_body={},
            timeout_seconds=60,
            raise_on_error=False,
        )

        # Fallback caso o endpoint rejeite corpo JSON vazio
        if code in (400, 415):
            code, payload = await self._request(
                "PUT",
                path,
                timeout_seconds=60,
                raise_on_error=False,
            )

        api_status = str(payload.get("status", "")).lower()
        if code >= 400 or api_status == "error":
            err_msg = payload.get("message") or f"Erro HTTP {code}"
            raise DiscloudAPIError(err_msg, status_code=code)

        return APIResponse(
            status=str(payload.get("status", "ok")),
            message=str(payload.get("message") or default_msg),
            status_code=code,
            data=payload,
        )

    # --- USUÁRIO ---
    async def user_info(self) -> UserInfo:
        _, payload = await self._request("GET", "/user")
        return UserInfo.from_dict(payload.get("user") or {})

    # --- APLICAÇÕES ---
    async def app_info(self, target: str = "all") -> List[ApplicationInfo] | ApplicationInfo:
        status_code, payload = await self._request(
            "GET",
            f"/app/{target}",
            raise_on_error=(target != "all"),
        )
        if target == "all" and (
            status_code == 404 or str(payload.get("status", "")).lower() == "error"
        ):
            if status_code == 404:
                return []
            raise DiscloudAPIError(
                payload.get("message") or f"Erro HTTP {status_code}",
                status_code=status_code,
            )

        raw_apps = payload.get("apps")
        if target == "all":
            if isinstance(raw_apps, list):
                return [
                    ApplicationInfo.from_dict(a)
                    for a in raw_apps
                    if isinstance(a, dict)
                ]
            if isinstance(raw_apps, dict):
                return [ApplicationInfo.from_dict(raw_apps)]
            return []

        if isinstance(raw_apps, list):
            raw_apps = raw_apps[0] if raw_apps else {}
        return ApplicationInfo.from_dict(raw_apps or {})

    async def app_status(self, target: str) -> AppStatus:
        _, payload = await self._request("GET", f"/app/{target}/status")
        raw = payload.get("apps")
        if isinstance(raw, list):
            raw = raw[0] if raw else {}
        return AppStatus.from_dict(raw or {})

    async def logs(self, target: str) -> AppLogs:
        _, payload = await self._request("GET", f"/app/{target}/logs")
        raw = payload.get("apps")
        if isinstance(raw, list):
            raw = raw[0] if raw else {}
        return AppLogs.from_dict(raw or {})

    async def backup(self, target: str) -> AppBackup:
        _, payload = await self._request(
            "GET",
            f"/app/{target}/backup",
            timeout_seconds=90,
        )
        raw = payload.get("backups")
        if isinstance(raw, list):
            raw = raw[0] if raw else {}
        return AppBackup.from_dict(raw or {})

    async def start(self, app_id: str) -> APIResponse:
        return await self._lifecycle_action(
            app_id,
            "start",
            "Sua aplicação foi conectada.",
        )

    async def restart(self, app_id: str) -> APIResponse:
        return await self._lifecycle_action(
            app_id,
            "restart",
            "Sua aplicação foi reiniciada.",
        )

    async def stop(self, app_id: str) -> APIResponse:
        return await self._lifecycle_action(
            app_id,
            "stop",
            "Sua aplicação foi parada.",
        )

    async def ram(self, app_id: str, new_ram: int) -> APIResponse:
        code, payload = await self._request(
            "PUT",
            f"/app/{app_id}/ram",
            json_body={"ramMB": new_ram},
            raise_on_error=False,
        )
        status = str(payload.get("status") or ("ok" if code == 200 else "error"))
        default_msg = (
            "A memória do seu aplicativo foi alterada com sucesso."
            if status == "ok"
            else f"Erro HTTP {code}"
        )
        return APIResponse(
            status=status,
            message=str(payload.get("message") or default_msg),
            status_code=int(payload.get("statusCode") or code),
            data=payload,
        )

    async def update_profile(
        self,
        app_id: str,
        *,
        name: Optional[str] = None,
        avatar_url: Optional[str] = None,
    ) -> Tuple[bool, str]:
        body: Dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if avatar_url is not None:
            body["avatarURL"] = avatar_url

        code, payload = await self._request(
            "PUT",
            f"/app/{app_id}/profile",
            json_body=body,
            raise_on_error=False,
        )
        if code == 200 and str(payload.get("status", "ok")).lower() == "ok":
            return True, str(payload.get("message") or "Perfil atualizado.")
        return False, str(payload.get("message") or f"Erro HTTP {code} na API.")

    async def delete_app(self, app_id: str) -> APIResponse:
        code, payload = await self._request(
            "DELETE",
            f"/app/{app_id}/delete",
            raise_on_error=False,
        )
        status = str(payload.get("status") or ("ok" if code == 200 else "error"))
        if code >= 400 or status.lower() == "error":
            raise DiscloudAPIError(
                f"API Error {code}: {payload.get('message') or 'Falha ao deletar aplicação.'}",
                status_code=code,
            )
        return APIResponse(
            status=status,
            message=str(payload.get("message") or "Aplicação deletada com sucesso."),
            status_code=code,
            data=payload,
        )

    async def commit(self, app_id: str, file_bytes: bytes, filename: str) -> APIResponse:
        form = aiohttp.FormData()
        form.add_field(
            "file",
            file_bytes,
            filename=filename,
            content_type="application/zip",
        )
        code, payload = await self._request(
            "PUT",
            f"/app/{app_id}/commit",
            form_data=form,
            timeout_seconds=120,
            raise_on_error=False,
        )
        status = str(payload.get("status") or ("ok" if code == 200 else "error"))
        default_msg = (
            "Os arquivos foram sincronizados e o deploy iniciado."
            if status == "ok"
            else f"Erro HTTP {code} ao realizar commit."
        )
        return APIResponse(
            status=status,
            message=str(payload.get("message") or default_msg),
            status_code=int(payload.get("statusCode") or code),
            logs=payload.get("logs"),
            data=payload,
        )

    async def upload_app(
        self,
        file_bytes: bytes,
        filename: str,
        project_id: Optional[str] = None,
    ) -> APIResponse:
        form = aiohttp.FormData()
        form.add_field(
            "file",
            file_bytes,
            filename=filename,
            content_type="application/zip",
        )
        if project_id:
            form.add_field("projectId", project_id)

        code, payload = await self._request(
            "POST",
            "/upload",
            form_data=form,
            timeout_seconds=120,
            raise_on_error=False,
        )
        status = str(payload.get("status") or ("ok" if code == 200 else "error"))
        default_msg = (
            "Sua aplicação foi hospedada com sucesso."
            if status == "ok"
            else f"Erro HTTP {code} ao fazer upload."
        )
        return APIResponse(
            status=status,
            message=str(payload.get("message") or default_msg),
            status_code=int(payload.get("statusCode") or code),
            logs=payload.get("logs"),
            data=payload,
        )

    # --- PROJETOS E EQUIPES (TEAMS API V2) ---
    async def find_app_team(self, app_id: str) -> Tuple[Optional[str], Optional[str]]:
        """Localiza (project_id, team_id) associados a uma aplicação via /v2/projects."""
        code, payload = await self._request("GET", "/projects", raise_on_error=False)
        if code == 200 and str(payload.get("status", "")).lower() == "ok":
            projects = payload.get("data") or []
            for proj in projects:
                proj_id = proj.get("_id")
                if not proj_id:
                    continue
                d_code, d_payload = await self._request(
                    "GET",
                    f"/projects/{proj_id}",
                    raise_on_error=False,
                )
                if d_code != 200 or str(d_payload.get("status", "")).lower() != "ok":
                    continue
                detail = d_payload.get("data") or {}
                apps = detail.get("apps") or []
                for item in apps:
                    item_id = str(item.get("_id") or item.get("id") or "")
                    if item_id == str(app_id):
                        team_obj = detail.get("team")
                        team_id = proj.get("teamID") or (
                            team_obj.get("_id") if isinstance(team_obj, dict) else None
                        )
                        return str(proj_id), (str(team_id) if team_id else None)

        # Fallback: verifica apps acessíveis via /v2/teams/apps
        t_code, t_payload = await self._request("GET", "/teams/apps", raise_on_error=False)
        if t_code == 200 and str(t_payload.get("status", "")).lower() == "ok":
            for item in t_payload.get("data") or []:
                item_id = str(item.get("_id") or item.get("id") or "")
                if item_id == str(app_id) and item.get("teamID"):
                    return None, str(item["teamID"])

        return None, None

    async def get_team_members(self, team_id: str) -> List[TeamMember]:
        _, payload = await self._request("GET", f"/teams/{team_id}/members")
        raw_members = payload.get("data") or []
        return [TeamMember.from_dict(m) for m in raw_members if isinstance(m, dict)]

    async def add_team_member(self, team_id: str, user_id: str, role: str) -> APIResponse:
        code, payload = await self._request(
            "POST",
            f"/teams/{team_id}/members",
            json_body={"userID": user_id, "role": role},
        )
        return APIResponse(
            status=str(payload.get("status", "ok")),
            message=str(payload.get("message") or "Membro adicionado com sucesso."),
            status_code=code,
            data=payload.get("data"),
        )

    async def update_team_member_role(
        self,
        team_id: str,
        member_user_id: str,
        role: str,
    ) -> APIResponse:
        code, payload = await self._request(
            "PATCH",
            f"/teams/{team_id}/members/{member_user_id}",
            json_body={"role": role},
        )
        return APIResponse(
            status=str(payload.get("status", "ok")),
            message=str(payload.get("message") or "Cargo atualizado com sucesso."),
            status_code=code,
            data=payload.get("data"),
        )

    async def remove_team_member(self, team_id: str, member_user_id: str) -> APIResponse:
        code, payload = await self._request(
            "DELETE",
            f"/teams/{team_id}/members/{member_user_id}",
        )
        return APIResponse(
            status=str(payload.get("status", "ok")),
            message=str(payload.get("message") or "Membro removido com sucesso."),
            status_code=code,
            data=payload,
        )


discloud_client = DiscloudAPI(DISCLOUD_TOKEN)


class DiscloudManagerBot(commands.Bot):
    async def close(self) -> None:
        await discloud_client.close()
        await super().close()


intents = discord.Intents.default()
intents.message_content = True
bot = DiscloudManagerBot(command_prefix="!", intents=intents)


# --- HELPERS: BARRA DE PROGRESSO & PARSERS ---

def parse_to_mb(value_str: str) -> float:
    try:
        clean = str(value_str).upper().strip()
        if "GB" in clean:
            return float(clean.replace("GB", "").strip()) * 1024
        if "MB" in clean:
            return float(clean.replace("MB", "").strip())
        if "KB" in clean:
            return float(clean.replace("KB", "").strip()) / 1024
        if "B" in clean:
            return float(clean.replace("B", "").strip()) / (1024 * 1024)
        return float(clean)
    except Exception:
        return 0.0


def create_emoji_bar(current_str: str, total_str: str, length: int = 10) -> str:
    current = parse_to_mb(current_str)
    total = parse_to_mb(total_str)
    percent = min(1.0, current / total) if total > 0 else 0
    filled = int(length * percent)
    return "🟩" * filled + "⬛" * (length - filled)


def parse_iso_timestamp(iso_str: Optional[str]) -> Optional[int]:
    if not iso_str or not isinstance(iso_str, str):
        return None
    clean = iso_str.strip()
    if not clean or clean.lower() == "lifetime":
        return None
    try:
        clean = clean.replace("Z", "+00:00")
        clean = re.sub(r"(\.\d{6})\d+", r"\1", clean)
        dt = datetime.fromisoformat(clean)
        return int(dt.timestamp())
    except ValueError:
        return None


# --- VIEWS E SELECTS ESPECÍFICOS PARA EQUIPE (MODS / TEAMS) ---

class RoleSelect(Select):
    def __init__(self, current_role: Optional[str] = None):
        options = []
        for role_opt in VALID_TEAM_ROLES:
            options.append(
                discord.SelectOption(
                    label=role_opt.label,
                    value=role_opt.value,
                    description=role_opt.description,
                    emoji=role_opt.emoji,
                    default=(role_opt.value == current_role),
                )
            )

        super().__init__(
            custom_id="team_role_select",
            placeholder="Selecione o cargo na equipe...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: Interaction):
        await interaction.response.defer()


class ModRightsView(View):
    def __init__(
        self,
        team_id: str,
        mod_id: str,
        mode: str,
        dashboard_view,
        current_role: Optional[str] = None,
    ):
        super().__init__(timeout=300)
        self.team_id = team_id
        self.mod_id = mod_id
        self.mode = mode
        self.dashboard_view = dashboard_view

        self.role_select = RoleSelect(current_role)
        self.add_item(self.role_select)

    @discord.ui.button(label="Voltar", style=ButtonStyle.secondary, emoji="⬅️", row=2)
    async def cancel(self, interaction: Interaction, button: Button):
        await interaction.response.defer()
        await self.dashboard_view.update_dashboard(interaction)

    @discord.ui.button(label="Confirmar", style=ButtonStyle.success, emoji="✅", row=2)
    async def confirm(self, interaction: Interaction, button: Button):
        if not self.role_select.values:
            return await interaction.response.send_message(
                "❌ Selecione um cargo.",
                ephemeral=True,
            )

        await interaction.response.defer()

        try:
            selected_role = self.role_select.values[0]
            if self.mode == "add":
                result = await discloud_client.add_team_member(
                    team_id=self.team_id,
                    user_id=self.mod_id,
                    role=selected_role,
                )
                title = "Novo Moderador Adicionado"
            else:
                result = await discloud_client.update_team_member_role(
                    team_id=self.team_id,
                    member_user_id=self.mod_id,
                    role=selected_role,
                )
                title = "Permissões Editadas"

            self.dashboard_view.last_notification = {
                "title": f"{E_SUCCESS} {title}",
                "description": (
                    f"{result.message}\n"
                    f"**Mod:** `{self.mod_id}`\n"
                    f"**Cargo:** `{selected_role}`"
                ),
                "color": C_GREEN,
            }
            await self.dashboard_view.update_dashboard(interaction)

        except Exception as e:
            await interaction.followup.send(f"❌ Erro: {e}", ephemeral=True)


class ModListSelect(Select):
    def __init__(
        self,
        mods: List[TeamMember],
        mode: str,
        dashboard_view,
        team_id: str,
    ):
        self.mode = mode
        self.dashboard_view = dashboard_view
        self.team_id = team_id
        self.mods = mods

        options = []
        for mod in mods[:25]:
            label = f"{mod.username} ({mod.id})" if mod.username else f"Mod: {mod.id}"
            options.append(
                discord.SelectOption(
                    label=label[:100],
                    value=str(mod.id),
                    description=f"Cargo: {mod.role}",
                    emoji="👤",
                )
            )

        max_v = len(options) if mode == "remove" else 1
        placeholder_text = (
            "Selecione os moderadores para remover..."
            if mode == "remove"
            else "Selecione um moderador..."
        )

        super().__init__(
            custom_id="team_mod_list_select",
            placeholder=placeholder_text,
            min_values=1,
            max_values=max_v,
            options=options,
        )

    async def callback(self, interaction: Interaction):
        if self.mode == "remove":
            await interaction.response.defer()
            return

        if self.mode == "edit":
            mod_id = self.values[0]
            selected_mod = next((m for m in self.mods if str(m.id) == mod_id), None)
            current_role = selected_mod.role if selected_mod else None

            embed = discord.Embed(
                title=f"🛠️ Editando: {mod_id}",
                description=(
                    "O cargo atual já está marcado.\n"
                    "Modifique conforme necessário e clique em Confirmar."
                ),
                color=C_BLUE,
            )
            await interaction.response.edit_message(
                embed=embed,
                view=ModRightsView(
                    self.team_id,
                    mod_id,
                    "edit",
                    self.dashboard_view,
                    current_role=current_role,
                ),
            )


class ModSelectionView(View):
    def __init__(self, mods: List[TeamMember], mode: str, dashboard_view, team_id: str):
        super().__init__(timeout=300)
        self.dashboard_view = dashboard_view
        self.mode = mode
        self.team_id = team_id

        self.select_menu = ModListSelect(mods, mode, dashboard_view, team_id)
        self.add_item(self.select_menu)

        btn_back = Button(label="Voltar", style=ButtonStyle.secondary, emoji="⬅️", row=2)
        btn_back.callback = self.cancel
        self.add_item(btn_back)

        if mode == "remove":
            btn_confirm = Button(
                label="Confirmar Exclusão",
                style=ButtonStyle.danger,
                emoji="🗑️",
                row=2,
            )
            btn_confirm.callback = self.confirm_delete
            self.add_item(btn_confirm)

    async def cancel(self, interaction: Interaction):
        await interaction.response.defer()
        await self.dashboard_view.update_dashboard(interaction)

    async def confirm_delete(self, interaction: Interaction):
        selected_ids = self.select_menu.values
        if not selected_ids:
            return await interaction.response.send_message(
                "❌ Selecione pelo menos um moderador na lista acima.",
                ephemeral=True,
            )

        await self.dashboard_view.set_processing(
            interaction,
            f"Removendo {len(selected_ids)} moderadores",
        )

        results = []
        errors = 0

        for mod_id in selected_ids:
            try:
                await discloud_client.remove_team_member(self.team_id, mod_id)
                results.append(f"✅ `{mod_id}`: Removido")
            except Exception as e:
                errors += 1
                results.append(f"❌ `{mod_id}`: {str(e)}")

        report = "\n".join(results)
        if len(report) > 1000:
            report = report[:1000] + "\n...(mais)"

        color = C_GREEN if errors == 0 else C_GOLD
        title = "🗑️ Relatório de Remoção"

        self.dashboard_view.last_notification = {
            "title": title,
            "description": report,
            "color": color,
        }

        await self.dashboard_view.update_dashboard(interaction, silent_update=True)


# --- MODAIS GERAIS (TOOLS) ---

class ChangeNameModal(Modal, title="Alterar Nome da App"):
    new_name = TextInput(
        label="Novo Nome",
        placeholder="Digite o novo nome...",
        min_length=2,
        max_length=30,
        required=True,
    )

    def __init__(self, app_id: str, view_parent):
        super().__init__()
        self.app_id = app_id
        self.view_parent = view_parent

    async def on_submit(self, interaction: Interaction):
        await self.view_parent.set_processing(interaction, "Atualizando Perfil...")

        try:
            success, msg = await discloud_client.update_profile(
                self.app_id,
                name=self.new_name.value,
            )

            if success:
                if self.app_id in self.view_parent.apps_info_map:
                    self.view_parent.apps_info_map[self.app_id].name = self.new_name.value

                # --- EMBED PADRONIZADO ---
                embed = discord.Embed(
                    title=f"{E_SUCCESS} Nome Alterado!",
                    description=(
                        f"O nome da aplicação foi atualizado para **{self.new_name.value}**."
                    ),
                    color=C_GREEN,
                )
                embed.add_field(
                    name="📝 Detalhes da API",
                    value=f"```diff\n+ {msg}\n```",
                    inline=False,
                )
                embed.set_footer(
                    text="Discloud Manager • Perfil atualizado",
                    icon_url=interaction.client.user.display_avatar.url,
                )
                embed.timestamp = datetime.now()
            else:
                embed = discord.Embed(
                    title=f"{E_ERROR} Erro",
                    description=f"Falha ao alterar nome: {msg}",
                    color=C_RED,
                )

            await interaction.followup.send(embed=embed, ephemeral=True)
            await self.view_parent.update_dashboard(interaction, silent_update=True)

        except Exception as e:
            await interaction.followup.send(f"❌ Erro Crítico: {e}", ephemeral=True)
            await self.view_parent.update_dashboard(interaction, silent_update=True)


class ChangeAvatarModal(Modal, title="Alterar Avatar da App"):
    avatar_url = TextInput(
        label="URL da Nova Imagem",
        placeholder="https://i.imgur.com/...",
        required=True,
    )

    def __init__(self, app_id: str, view_parent):
        super().__init__()
        self.app_id = app_id
        self.view_parent = view_parent

    async def on_submit(self, interaction: Interaction):
        await self.view_parent.set_processing(interaction, "Atualizando Avatar...")

        try:
            success, msg = await discloud_client.update_profile(
                self.app_id,
                avatar_url=self.avatar_url.value,
            )

            if success:
                if self.app_id in self.view_parent.apps_info_map:
                    self.view_parent.apps_info_map[self.app_id].avatarURL = (
                        self.avatar_url.value
                    )

                # --- EMBED PADRONIZADO ---
                embed = discord.Embed(
                    title=f"{E_SUCCESS} Avatar Alterado!",
                    description="O avatar da aplicação foi atualizado com sucesso.",
                    color=C_GREEN,
                )
                embed.set_thumbnail(url=self.avatar_url.value)
                embed.add_field(
                    name="📝 Detalhes da API",
                    value=f"```diff\n+ {msg}\n```",
                    inline=False,
                )
                embed.set_footer(
                    text="Discloud Manager • Perfil atualizado",
                    icon_url=interaction.client.user.display_avatar.url,
                )
                embed.timestamp = datetime.now()
            else:
                embed = discord.Embed(
                    title=f"{E_ERROR} Erro",
                    description=f"Falha ao alterar avatar: {msg}",
                    color=C_RED,
                )

            await interaction.followup.send(embed=embed, ephemeral=True)
            await self.view_parent.update_dashboard(interaction, silent_update=True)

        except Exception as e:
            await interaction.followup.send(f"❌ Erro Crítico: {e}", ephemeral=True)
            await self.view_parent.update_dashboard(interaction, silent_update=True)


class AddModIdModal(Modal, title="Adicionar Moderador"):
    mod_id = TextInput(
        label="Discord ID do Usuário",
        min_length=15,
        max_length=20,
        required=True,
        placeholder="Ex: 123456789...",
    )

    def __init__(self, team_id: str, view_parent):
        super().__init__()
        self.team_id = team_id
        self.view_parent = view_parent

    async def on_submit(self, interaction: Interaction):
        embed = discord.Embed(
            title=f"👤 Novo Mod: {self.mod_id.value}",
            description="Selecione o cargo inicial na equipe e clique em Confirmar.",
            color=C_GREEN,
        )
        await interaction.response.edit_message(
            embed=embed,
            view=ModRightsView(self.team_id, self.mod_id.value, "add", self.view_parent),
        )


class RamModal(Modal, title="Alterar Memória RAM"):
    ram_input = TextInput(
        label="Nova Quantidade (MB)",
        placeholder="Ex: 512, 1024...",
        min_length=2,
        max_length=5,
        required=True,
    )

    def __init__(self, app_id: str, view_parent):
        super().__init__()
        self.app_id = app_id
        self.view_parent = view_parent

    async def on_submit(self, interaction: Interaction):
        try:
            amount = int(self.ram_input.value)
        except ValueError:
            return await interaction.response.send_message(
                "❌ Valor inválido.",
                ephemeral=True,
            )

        await self.view_parent.set_processing(
            interaction,
            f"Alterando RAM para {amount}MB",
        )

        try:
            result = await discloud_client.ram(app_id=self.app_id, new_ram=amount)
            start_msg = "A aplicação permaneceu desligada."

            if result.status == "ok":
                try:
                    await asyncio.sleep(2)
                    await discloud_client.start(self.app_id)
                    start_msg = "Reiniciando aplicação automaticamente..."
                except Exception:
                    pass

            is_success = result.status == "ok"
            api_msg = result.message.replace("ramMB", "RAM")

            # --- EMBED PADRONIZADO ---
            if is_success:
                embed = discord.Embed(
                    title=f"{E_SUCCESS} RAM Alterada!",
                    description=(
                        f"A quantidade de memória foi ajustada para **{amount}MB**."
                    ),
                    color=C_GREEN,
                )
                clean_msg = api_msg if api_msg.startswith("+") else f"+ {api_msg}"

                embed.add_field(
                    name="📝 Detalhes da API",
                    value=f"```diff\n{clean_msg}\n```",
                    inline=False,
                )

                if "Reiniciando" in start_msg:
                    embed.add_field(
                        name="🚀 Ação Adicional",
                        value="O sistema tentou reiniciar a aplicação automaticamente.",
                        inline=False,
                    )

                embed.set_footer(
                    text="Discloud Manager • Configuração atualizada",
                    icon_url=interaction.client.user.display_avatar.url,
                )
                embed.timestamp = datetime.now()
            else:
                embed = discord.Embed(
                    title=f"{E_ERROR} Erro ao alterar RAM",
                    description=api_msg,
                    color=C_RED,
                )

            await interaction.followup.send(embed=embed, ephemeral=True)
            await self.view_parent.update_dashboard(interaction, silent_update=True)

        except Exception as e:
            await interaction.followup.send(
                f"❌ Erro ao alterar RAM: {e}",
                ephemeral=True,
            )
            await self.view_parent.update_dashboard(interaction, silent_update=True)


class DeleteAppModal(Modal, title="DELETAR APLICAÇÃO"):
    confirm_input = TextInput(
        label="Carregando...",
        placeholder="Digite o ID da aplicação aqui...",
        style=discord.TextStyle.short,
        required=True,
    )

    def __init__(self, app_id: str, view_parent):
        super().__init__()
        self.app_id = app_id
        self.view_parent = view_parent

        self.confirm_input.label = f"Para confirmar, digite: {app_id}"
        if len(self.confirm_input.label) > 45:
            self.confirm_input.label = f"Digite: {app_id}"[:45]

    async def on_submit(self, interaction: Interaction):
        if self.confirm_input.value != self.app_id:
            return await interaction.response.send_message(
                f"❌ **Confirmação Incorreta.**\n"
                f"Você digitou `{self.confirm_input.value}`\n"
                f"O ID correto é `{self.app_id}`.",
                ephemeral=True,
            )

        await self.view_parent.set_processing(
            interaction,
            f"Deletando App: {self.app_id}",
        )

        try:
            res = await discloud_client.delete_app(self.app_id)

            embed = discord.Embed(
                title=f"{E_SUCCESS} Aplicação Deletada!",
                description=(
                    f"A aplicação **{self.app_id}** foi removida permanentemente."
                ),
                color=C_GREEN,
            )
            embed.add_field(
                name="📝 Detalhes da API",
                value=f"```diff\n- {res.message}\n```",
            )
            embed.set_footer(
                text="Discloud Manager • App removido",
                icon_url=interaction.client.user.display_avatar.url,
            )
            embed.timestamp = datetime.now()

            await interaction.followup.send(embed=embed, ephemeral=True)

            self.view_parent.selected_app_id = None
            self.view_parent.current_mode = "home"
            await self.view_parent.update_dashboard(interaction, silent_update=True)

        except Exception as e:
            embed = discord.Embed(
                title=f"{E_ERROR} Falha ao Deletar",
                description=f"Não foi possível deletar a aplicação **{self.app_id}**.",
                color=C_RED,
            )
            embed.add_field(name="Erro Técnico", value=f"```\n{str(e)}\n```")
            await interaction.followup.send(embed=embed, ephemeral=True)
            await self.view_parent.update_dashboard(interaction, silent_update=True)


# --- UI COMPONENTES ---

class AppSelect(Select):
    def __init__(self, apps: List[ApplicationInfo], selected_id: Optional[str] = None):
        options = []
        for app in apps[:25]:
            emoji = E_ONLINE if app.online else E_OFFLINE
            label = app.name[:100]
            desc = f"ID: {app.id} | {app.lang}"[:100]
            is_selected = str(app.id) == str(selected_id)
            options.append(
                discord.SelectOption(
                    label=label,
                    value=str(app.id),
                    description=desc,
                    emoji=emoji,
                    default=is_selected,
                )
            )

        if not options:
            options.append(
                discord.SelectOption(
                    label="Nenhuma aplicação encontrada",
                    value="none",
                    description="Use /upload para começar",
                    emoji="📂",
                )
            )

        super().__init__(
            custom_id="app_select",
            placeholder="📂 Selecione uma aplicação ...",
            min_values=1,
            max_values=1,
            row=0,
            options=options,
        )

    async def callback(self, interaction: Interaction):
        if self.values[0] == "none":
            return await interaction.response.defer()

        await interaction.response.defer()
        self.view.selected_app_id = self.values[0]
        self.view.current_mode = "status"
        await self.view.update_dashboard(interaction)


class DashboardView(View):
    def __init__(self, apps_info: List[ApplicationInfo]):
        super().__init__(timeout=600)
        self.apps_info_map: Dict[str, ApplicationInfo] = {
            app.id: app for app in apps_info
        }
        self.selected_app_id: Optional[str] = None
        self.current_mode: str = "home"
        self.last_notification: Optional[Dict[str, Any]] = None
        self._current_mods_cache: List[TeamMember] = []
        self._current_team_id: Optional[str] = None
        self._lock = asyncio.Lock()

        self.add_item(AppSelect(apps_info))
        self.create_nav_buttons()
        self._apply_nav_styles()

    @property
    def current_app_name(self) -> str:
        if self.selected_app_id and self.selected_app_id in self.apps_info_map:
            return self.apps_info_map[self.selected_app_id].name
        return "Desconhecido"

    def create_nav_buttons(self):
        self.add_item(
            Button(
                label="Início",
                emoji=E_HOME,
                style=ButtonStyle.secondary,
                custom_id="mode_home",
                row=1,
            )
        )
        self.add_item(
            Button(
                label="Status",
                emoji="📊",
                style=ButtonStyle.primary,
                custom_id="mode_status",
                row=1,
            )
        )
        self.add_item(
            Button(
                label="Controle",
                emoji="<:controle:1446905259191570464>",
                style=ButtonStyle.secondary,
                custom_id="mode_control",
                row=1,
            )
        )
        self.add_item(
            Button(
                label="Logs",
                emoji="<:terminal:1446262228121686088>",
                style=ButtonStyle.secondary,
                custom_id="mode_logs",
                row=1,
            )
        )
        self.add_item(
            Button(
                label="Tools",
                emoji="<:tools:1446905257417248818>",
                style=ButtonStyle.secondary,
                custom_id="mode_tools",
                row=2,
            )
        )
        self.add_item(
            Button(
                label="Mods",
                emoji="🛡️",
                style=ButtonStyle.secondary,
                custom_id="mode_mods",
                row=2,
            )
        )

        for child in self.children:
            if isinstance(child, Button) and getattr(child, "custom_id", "").startswith(
                "mode_"
            ):
                child.callback = self.nav_callback

    def _apply_nav_styles(self):
        for item in self.children:
            item.disabled = False
            if isinstance(item, Button) and getattr(
                item, "custom_id", ""
            ).startswith("mode_"):
                if self.current_mode == "home":
                    if item.custom_id != "mode_home":
                        item.style = ButtonStyle.secondary
                    else:
                        item.style = ButtonStyle.success
                        item.disabled = True
                else:
                    if item.custom_id == f"mode_{self.current_mode}":
                        item.style = ButtonStyle.success
                        item.disabled = True
                    else:
                        item.style = ButtonStyle.secondary

    async def nav_callback(self, interaction: Interaction):
        mode = interaction.data["custom_id"].replace("mode_", "")
        if mode == "home":
            self.selected_app_id = None
            self.current_mode = "home"
        else:
            if not self.selected_app_id:
                return await interaction.response.send_message(
                    "⚠️ Selecione uma aplicação no menu primeiro.",
                    ephemeral=True,
                )
            self.current_mode = mode
        await interaction.response.defer()
        await self.update_dashboard(interaction)

    async def set_processing(self, interaction: Interaction, action_name: str):
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(
            title=f"{E_LOADING} Processando: {action_name}...",
            description="Aguarde enquanto a Discloud processa sua solicitação...",
            color=C_GOLD,
        )
        if not interaction.response.is_done():
            await interaction.response.edit_message(embed=embed, view=self)
        else:
            try:
                await interaction.edit_original_response(embed=embed, view=self)
            except Exception:
                pass

    async def show_error(self, interaction: Interaction, error: Exception, action_name: str):
        for item in self.children:
            item.disabled = False
        embed = discord.Embed(
            title=f"{E_ERROR} Erro: {action_name}",
            description=f"```{error}```",
            color=C_RED,
        )
        try:
            if not interaction.response.is_done():
                await interaction.response.edit_message(embed=embed, view=self)
            else:
                await interaction.edit_original_response(embed=embed, view=self)
        except Exception:
            pass

    async def update_dashboard(
        self,
        interaction: Interaction,
        silent_update: bool = False,
    ):
        async with self._lock:
            try:
                try:
                    apps = await discloud_client.app_info("all")
                    apps = apps if isinstance(apps, list) else [apps] if apps else []
                    self.apps_info_map = {app.id: app for app in apps}
                except Exception as e:
                    print(f"Erro ao atualizar lista de apps: {e}")
                    apps = list(self.apps_info_map.values())

                if self.selected_app_id and self.selected_app_id not in self.apps_info_map:
                    self.selected_app_id = None
                    self.current_mode = "home"
                    if self.last_notification is None:
                        self.last_notification = {
                            "title": "⚠️ Aviso",
                            "description": "A aplicação selecionada não existe mais.",
                            "color": C_GOLD,
                        }

                # 1. Buscar dados e montar embed ANTES de limpar os itens da View
                embed = None
                if self.current_mode == "home" or self.selected_app_id is None:
                    embed = await self.build_home_view(interaction.user)
                elif self.current_mode == "status":
                    embed = await self.build_status_view()
                elif self.current_mode == "control":
                    embed = discord.Embed(
                        title=f"<:controle:1446905259191570464> Controle: {self.current_app_name}",
                        color=C_GOLD,
                        description="Gerencie a sua aplicação.",
                    )
                elif self.current_mode == "logs":
                    embed = await self.build_logs_view()
                elif self.current_mode == "tools":
                    embed = await self.build_tools_view()
                elif self.current_mode == "mods":
                    embed = await self.build_mods_view()

                if self.last_notification and embed is not None:
                    embed.insert_field_at(
                        0,
                        name=self.last_notification["title"],
                        value=self.last_notification["description"],
                        inline=False,
                    )
                    embed.color = self.last_notification.get("color", embed.color)
                    self.last_notification = None

                # 2. Reconstruir itens da View de forma síncrona (sem awaits no meio)
                self.clear_items()
                self.add_item(AppSelect(apps, self.selected_app_id))
                self.create_nav_buttons()
                self._apply_nav_styles()

                if self.current_mode == "status" and self.selected_app_id:
                    btn_ref = Button(
                        label="Atualizar",
                        emoji="🔄",
                        style=ButtonStyle.gray,
                        custom_id="btn_refresh_status",
                        row=3,
                    )
                    btn_ref.callback = self.refresh_click
                    self.add_item(btn_ref)
                elif self.current_mode == "control" and self.selected_app_id:
                    self.add_control_buttons()
                elif self.current_mode == "logs" and self.selected_app_id:
                    btn_ref = Button(
                        label="Atualizar Logs",
                        emoji="🔄",
                        style=ButtonStyle.primary,
                        custom_id="btn_refresh_logs",
                        row=3,
                    )
                    btn_ref.callback = self.refresh_click
                    self.add_item(btn_ref)
                elif self.current_mode == "tools" and self.selected_app_id:
                    self.add_tools_buttons()
                elif self.current_mode == "mods" and self.selected_app_id:
                    self.add_mods_buttons()

                # 3. Enviar atualização da mensagem ao Discord
                if silent_update:
                    if interaction.message:
                        await interaction.message.edit(embed=embed, view=self)
                    else:
                        await interaction.edit_original_response(embed=embed, view=self)
                elif interaction.response.is_done():
                    try:
                        await interaction.edit_original_response(embed=embed, view=self)
                    except discord.NotFound:
                        if interaction.message:
                            await interaction.message.edit(embed=embed, view=self)
                else:
                    await interaction.response.edit_message(embed=embed, view=self)

            except Exception as e:
                if not silent_update:
                    await self.show_error(interaction, e, "Carregar Painel")
                else:
                    print(f"Erro update silencioso: {e}")

    async def refresh_click(self, interaction: Interaction):
        await interaction.response.defer()
        await self.update_dashboard(interaction)

    def clear_dynamic_buttons(self):
        pass

    async def build_home_view(self, user_discord) -> discord.Embed:
        user = await discloud_client.user_info()
        apps = list(self.apps_info_map.values())

        embed = discord.Embed(title=f"{E_PLAN} Olá, Disclouder!", color=C_PURPLE)
        embed.set_thumbnail(url=user_discord.display_avatar.url)
        embed.add_field(name="🆔 Usuário", value=f"`{user.id}`", inline=True)
        embed.add_field(name="💎 Plano", value=f"**{user.plan}**", inline=True)

        expire_str = "Vitalício"
        if user.plan_data_end:
            ts = parse_iso_timestamp(user.plan_data_end)
            if ts is not None:
                expire_str = f"<t:{ts}:f>"
            elif str(user.plan_data_end).strip().lower() != "lifetime":
                expire_str = str(user.plan_data_end)
        embed.add_field(name="🗓️ Validade", value=expire_str, inline=True)

        bar = create_emoji_bar(str(user.using_ram), str(user.total_ram))
        embed.add_field(
            name=f"{E_RAM} RAM Global ({user.using_ram}MB / {user.total_ram}MB)",
            value=f"{bar}",
            inline=False,
        )

        app_list_lines = [f"• **{app.name}** (`{app.id}`)" for app in apps]
        if not app_list_lines:
            embed.add_field(
                name="📂 Minhas aplicações",
                value="Nenhuma aplicação encontrada.",
                inline=False,
            )
        else:
            current_chunk = ""
            field_idx = 1
            for line in app_list_lines:
                if len(current_chunk) + len(line) + 2 >= 1000:
                    name = (
                        "📂 Minhas aplicações"
                        if field_idx == 1
                        else f"📂 Aplicações ({field_idx})"
                    )
                    embed.add_field(name=name, value=current_chunk, inline=False)
                    current_chunk = ""
                    field_idx += 1
                current_chunk += line + "\n"
            if current_chunk:
                name = (
                    "📂 Minhas aplicações"
                    if field_idx == 1
                    else f"📂 Aplicações ({field_idx})"
                )
                embed.add_field(name=name, value=current_chunk, inline=False)

        embed.set_footer(
            text="Selecione uma aplicação no menu abaixo.",
            icon_url=bot.user.display_avatar.url,
        )
        return embed

    async def build_status_view(self) -> discord.Embed:
        status = await discloud_client.app_status(target=self.selected_app_id)
        info = self.apps_info_map.get(self.selected_app_id)
        color = C_GREEN if status.status == "Online" else C_RED
        embed = discord.Embed(title=f"App: {self.current_app_name}", color=color)

        if info and info.avatarURL:
            embed.set_thumbnail(url=info.avatarURL)

        app_type = "Desconhecido"
        if info:
            if info.type == 0:
                app_type = "Bot"
            elif info.type == 1:
                app_type = "Site"
            else:
                app_type = str(info.type)

        desc_lines = [
            f"**🆔 ID:** `{status.id}`",
            f"**🤖 Tipo:** `{app_type}`",
            f"**<:linguagem:1445919040697794652> Linguagem:** `{info.lang if info else '?'}`",
            f"**📂 Arquivo Principal:** `{info.mainFile if info else '?'}`",
        ]
        embed.description = "\n".join(desc_lines)

        container_status = (
            "🟢 Online" if status.status == "Online" else f"🔴 {status.status}"
        )
        embed.add_field(
            name="<:container:1445920562298880011> Container",
            value=f"**{container_status}**",
            inline=True,
        )
        embed.add_field(name=f"{E_CPU} CPU", value=f"`{status.cpu}`", inline=True)

        ram_bar = create_emoji_bar(status.memory_using, status.memory_available)
        embed.add_field(
            name=f"{E_RAM} RAM ({status.memory_using} / {status.memory_available})",
            value=f"{ram_bar}",
            inline=False,
        )

        net = f"⬇️ {status.net_down} | ⬆️ {status.net_up}"
        embed.add_field(name=f"{E_NET} Rede", value=f"`{net}`", inline=True)
        embed.add_field(name=f"{E_SSD} SSD", value=f"`{status.ssd}`", inline=True)

        uptime = "🔴 Desligado"
        if status.status == "Online":
            ts = parse_iso_timestamp(status.started_at)
            uptime = f"<t:{ts}:R>" if ts is not None else status.last_restart

        embed.add_field(name="🕒 Uptime", value=f"{uptime}", inline=True)

        git_msg = "Desativado ❌"
        if info and info.autoDeployGit and info.autoDeployGit.lower() != "no":
            git_msg = "Ativo ✅"
        embed.add_field(
            name="<:git:1445928668055474187> Integração Git",
            value=git_msg,
            inline=True,
        )

        restart_msg = "Desativado ❌"
        if info and info.autoRestart:
            restart_msg = "Ativo ✅"
        embed.add_field(name="🔄 Auto Restart", value=restart_msg, inline=True)

        if info and info.ramKilled:
            embed.add_field(
                name=f"{E_WARN} Alerta Crítico",
                value="O bot foi reiniciado por falta de RAM.",
                inline=False,
            )

        embed.set_footer(text="Discloud Manager", icon_url=bot.user.display_avatar.url)
        return embed

    async def build_tools_view(self) -> discord.Embed:
        embed = discord.Embed(
            title=f"<:tools:1446905257417248818> Caixa de Ferramentas: {self.current_app_name}",
            color=C_BLUE,
        )
        embed.description = "Utilitários avançados para manutenção."
        embed.add_field(
            name="<:backup:1446905215050842254> Backup",
            value="Baixar código-fonte.",
            inline=True,
        )
        embed.add_field(
            name="<:memoriaram:1445901548638048489> RAM",
            value="Alterar memória RAM.",
            inline=True,
        )
        embed.add_field(name="📦 Update", value="Use `/commit`.", inline=True)
        return embed

    async def build_logs_view(self) -> discord.Embed:
        logs = await discloud_client.logs(target=self.selected_app_id)
        content = (logs.small or "Sem logs disponíveis.")[:1000]
        embed = discord.Embed(
            title=f"<:terminal:1446262228121686088> Terminal: {self.current_app_name}",
            color=C_DARK,
            description=f"```bash\n{content}\n```",
        )
        if len(content) >= 1000:
            embed.description += "\n*(Logs cortados)*"
        full_log_url = logs.url if logs.url else "https://discloud.com/dashboard"
        embed.add_field(
            name="🔗 Completo",
            value=f"[Ver logs completos no navegador]({full_log_url})",
        )
        return embed

    async def build_mods_view(self) -> discord.Embed:
        _, team_id = await discloud_client.find_app_team(self.selected_app_id)
        self._current_team_id = team_id
        embed = discord.Embed(
            title=f"{E_MODS} Equipe: {self.current_app_name}",
            color=C_PURPLE,
        )

        if not team_id:
            self._current_mods_cache = []
            embed.description = (
                "Esta aplicação não está vinculada a um Projeto com Equipe (Team) na Discloud."
            )
            return embed

        members = await discloud_client.get_team_members(team_id)
        self._current_mods_cache = [
            m for m in members if m.role.lower() != "owner"
        ]

        if not members:
            embed.description = "Nenhum moderador extra configurado."
            return embed

        for member in members:
            title_name = (
                f"👤 {member.username} ({member.id})"
                if member.username
                else f"👤 {member.id}"
            )
            embed.add_field(
                name=title_name,
                value=f"Cargo: `{member.role}`",
                inline=False,
            )
        return embed

    def add_control_buttons(self):
        self.make_btn("Iniciar", E_ONLINE, ButtonStyle.success, discloud_client.start)
        self.make_btn("Reiniciar", "🔄", ButtonStyle.primary, discloud_client.restart)
        self.make_btn("Parar", E_OFFLINE, ButtonStyle.danger, discloud_client.stop)

    def add_tools_buttons(self):
        # Backup
        btn_bkp = Button(
            label="Baixar Backup",
            emoji="<:backup:1446905215050842254>",
            style=ButtonStyle.secondary,
            custom_id="tool_backup",
            row=3,
        )

        async def bkp_cb(i: Interaction):
            await self.set_processing(i, "Gerando Backup")
            try:
                b = await discloud_client.backup(self.selected_app_id)
                if not b.url:
                    raise DiscloudAPIError("A API não retornou uma URL de backup.")
                link_button = Button(
                    label="Baixar Backup",
                    style=ButtonStyle.link,
                    url=b.url,
                    emoji="<:backup:1446905215050842254>",
                )
                link_view = View()
                link_view.add_item(link_button)

                embed = discord.Embed(
                    title=f"{E_SUCCESS} Backup Gerado!",
                    description="Clique no botão abaixo para baixar.",
                    color=C_GREEN,
                )
                embed.set_footer(
                    text="Discloud Manager",
                    icon_url=i.client.user.display_avatar.url,
                )
                embed.timestamp = datetime.now()

                await i.followup.send(embed=embed, view=link_view, ephemeral=True)
            except Exception as e:
                await i.followup.send(f"❌ Erro: {e}", ephemeral=True)
            await self.update_dashboard(i, silent_update=True)

        btn_bkp.callback = bkp_cb
        self.add_item(btn_bkp)

        # RAM
        btn_ram = Button(
            label="Mudar RAM",
            emoji=E_RAM,
            style=ButtonStyle.secondary,
            custom_id="tool_ram",
            row=3,
        )

        async def ram_cb(i: Interaction):
            await i.response.send_modal(RamModal(self.selected_app_id, self))

        btn_ram.callback = ram_cb
        self.add_item(btn_ram)

        # Nome
        btn_name = Button(
            label="Mudar Nome",
            emoji="✏️",
            style=ButtonStyle.secondary,
            custom_id="tool_name",
            row=3,
        )

        async def name_cb(i: Interaction):
            await i.response.send_modal(ChangeNameModal(self.selected_app_id, self))

        btn_name.callback = name_cb
        self.add_item(btn_name)

        # Avatar
        btn_avatar = Button(
            label="Mudar Avatar",
            emoji="🖼️",
            style=ButtonStyle.secondary,
            custom_id="tool_avatar",
            row=3,
        )

        async def avatar_cb(i: Interaction):
            await i.response.send_modal(ChangeAvatarModal(self.selected_app_id, self))

        btn_avatar.callback = avatar_cb
        self.add_item(btn_avatar)

        # Deletar
        btn_del = Button(
            label="Deletar App",
            emoji="🗑️",
            style=ButtonStyle.danger,
            custom_id="tool_delete",
            row=3,
        )

        async def del_cb(i: Interaction):
            await i.response.send_modal(DeleteAppModal(self.selected_app_id, self))

        btn_del.callback = del_cb
        self.add_item(btn_del)

    def add_mods_buttons(self):
        btn_add = Button(
            label="Adicionar",
            emoji="➕",
            style=ButtonStyle.success,
            custom_id="mod_add",
            row=3,
        )

        async def add(i: Interaction):
            if not self._current_team_id:
                return await i.response.send_message(
                    "❌ Vincule esta aplicação a um Projeto com Equipe (Team) na Discloud primeiro.",
                    ephemeral=True,
                )
            await i.response.send_modal(AddModIdModal(self._current_team_id, self))

        btn_add.callback = add
        self.add_item(btn_add)

        btn_edit = Button(
            label="Editar",
            emoji="✏️",
            style=ButtonStyle.primary,
            custom_id="mod_edit",
            row=3,
        )

        async def edit(i: Interaction):
            if not self._current_team_id or not self._current_mods_cache:
                return await i.response.send_message("❌ Sem mods.", ephemeral=True)
            embed = discord.Embed(
                title="✏️ Editar Moderador",
                description="Selecione abaixo:",
                color=C_BLUE,
            )
            await i.response.edit_message(
                embed=embed,
                view=ModSelectionView(
                    self._current_mods_cache,
                    "edit",
                    self,
                    self._current_team_id,
                ),
            )

        btn_edit.callback = edit
        self.add_item(btn_edit)

        btn_rem = Button(
            label="Remover",
            emoji="🗑️",
            style=ButtonStyle.danger,
            custom_id="mod_remove",
            row=3,
        )

        async def rem(i: Interaction):
            if not self._current_team_id or not self._current_mods_cache:
                return await i.response.send_message("❌ Sem mods.", ephemeral=True)
            embed = discord.Embed(
                title="🗑️ Remover Moderador",
                description="Selecione abaixo:",
                color=C_RED,
            )
            await i.response.edit_message(
                embed=embed,
                view=ModSelectionView(
                    self._current_mods_cache,
                    "remove",
                    self,
                    self._current_team_id,
                ),
            )

        btn_rem.callback = rem
        self.add_item(btn_rem)

    def make_btn(self, lbl: str, emj: str, style: ButtonStyle, func):
        btn = Button(
            label=lbl,
            emoji=emj,
            style=style,
            custom_id=f"ctrl_{lbl.lower()}",
            row=3,
        )

        async def cb(i: Interaction):
            await self.set_processing(i, lbl)
            try:
                res = await func(self.selected_app_id)

                # --- EMBED PADRONIZADO (Sucesso) ---
                action_map = {
                    "Iniciar": "Iniciada",
                    "Parar": "Parada",
                    "Reiniciar": "Reiniciada",
                }
                past_tense = action_map.get(lbl, lbl + "do")

                embed = discord.Embed(
                    title=f"{E_SUCCESS} Aplicação {past_tense}!",
                    description=(
                        f"O comando de **{lbl.lower()}** foi enviado com sucesso para a Discloud."
                    ),
                    color=C_GREEN,
                )

                clean_msg = (
                    res.message if res.message.startswith("+") else f"+ {res.message}"
                )

                embed.add_field(
                    name="📝 Detalhes da API",
                    value=f"```diff\n{clean_msg}\n```",
                    inline=False,
                )
                embed.set_footer(
                    text=f"Discloud Manager • {lbl}",
                    icon_url=i.client.user.display_avatar.url,
                )
                embed.timestamp = datetime.now()

                await i.followup.send(embed=embed, ephemeral=True)

                self.current_mode = "status"
                await self.update_dashboard(i, silent_update=True)

            except Exception as e:
                err_msg = str(e).lower()
                if any(x in err_msg for x in ["já está", "ja esta", "already"]):
                    friendly_text = "⚠️ O estado já corresponde ao solicitado."
                    if any(
                        x in err_msg for x in ["desligado", "offline", "stop", "parado"]
                    ):
                        friendly_text = "⚠️ A aplicação já está desligada."
                    elif any(
                        x in err_msg for x in ["ligado", "online", "start", "rodando"]
                    ):
                        friendly_text = "⚠️ A aplicação já está ligada."

                    await i.followup.send(friendly_text, ephemeral=True)
                    await self.update_dashboard(i, silent_update=True)
                else:
                    await self.show_error(i, e, lbl)

        btn.callback = cb
        self.add_item(btn)


# --- COMANDOS ---

@bot.event
async def on_ready():
    print(f"✅ Painel Online: {bot.user}")
    activity = discord.Game(name="Discloud Dashboard • Meu Manager!")
    await bot.change_presence(status=discord.Status.online, activity=activity)


@bot.command(name="sync")
async def sync(ctx):
    if not ctx.author.guild_permissions.administrator:
        return
    msg = await ctx.send("⏳ Sincronizando...")
    bot.tree.clear_commands(guild=ctx.guild)
    bot.tree.copy_global_to(guild=ctx.guild)
    await bot.tree.sync(guild=ctx.guild)
    await msg.edit(content="✅ Painel sincronizado!")


@bot.tree.command(name="painel", description="Abre o painel de gerenciamento Discloud")
async def painel(interaction: Interaction):
    await interaction.response.defer()
    try:
        apps = await discloud_client.app_info("all")
        apps = apps if isinstance(apps, list) else [apps] if apps else []
        view = DashboardView(apps)
        embed = await view.build_home_view(interaction.user)
        await interaction.followup.send(embed=embed, view=view)
    except Exception as e:
        await interaction.followup.send(f"❌ Erro ao abrir painel: {e}")


@bot.tree.command(name="commit", description="Fazer Upload/Update do Bot (.zip)")
@app_commands.describe(app_id="ID do App", file_attachment="Arquivo .zip")
async def commit(
    interaction: Interaction,
    app_id: str,
    file_attachment: discord.Attachment,
):
    if not file_attachment.filename.endswith(".zip"):
        return await interaction.response.send_message(
            "❌ **Erro de Formato:** O arquivo precisa terminar em `.zip`.",
            ephemeral=True,
        )

    await interaction.response.defer()

    loading_embed = discord.Embed(
        title="📦 Preparando Commit",
        description="Iniciando o envio dos arquivos para a Discloud...",
        color=C_GOLD,
    )
    loading_embed.add_field(
        name="📂 Arquivo",
        value=f"`{file_attachment.filename}`",
        inline=True,
    )
    loading_embed.add_field(name="🆔 Aplicação", value=f"`{app_id}`", inline=True)
    loading_embed.set_footer(
        text="Aguarde, processando upload...",
        icon_url="https://cdn.discordapp.com/emojis/1136665045474320455.gif",
    )

    await interaction.followup.send(embed=loading_embed)

    try:
        file_bytes = await file_attachment.read()
        res = await discloud_client.commit(app_id, file_bytes, file_attachment.filename)

        if res.status == "ok":
            success_embed = discord.Embed(
                title=f"{E_SUCCESS} Atualização Concluída!",
                description=(
                    f"Os arquivos da aplicação **{app_id}** foram atualizados com sucesso na nuvem."
                ),
                color=C_GREEN,
            )
            msg_formatada = res.message
            if "The files of your app have been updated" in msg_formatada:
                msg_formatada = "Os arquivos foram sincronizados e o deploy iniciado."

            # --- PADRÃO DIFF ---
            success_embed.add_field(
                name="📝 Detalhes da API",
                value=f"```diff\n+ {msg_formatada}\n```",
                inline=False,
            )
            success_embed.set_footer(
                text="Discloud Manager • Deploy realizado",
                icon_url=interaction.client.user.display_avatar.url,
            )
            success_embed.timestamp = datetime.now()

            await interaction.edit_original_response(embed=success_embed)
        else:
            error_embed = discord.Embed(
                title=f"{E_ERROR} Falha na Atualização",
                description="Houve um problema ao processar seu commit na Discloud.",
                color=C_RED,
            )
            detail_text = res.message
            if res.logs:
                detail_text = f"{detail_text}\n\n{res.logs}"
            error_embed.add_field(
                name="🔍 Detalhes do Erro",
                value=f"```yaml\n{detail_text[:980]}\n```",
                inline=False,
            )
            error_embed.set_footer(
                text="Verifique o ID da aplicação e o arquivo ZIP."
            )

            await interaction.edit_original_response(embed=error_embed)

    except Exception as e:
        fail_embed = discord.Embed(
            title=f"{E_WARN} Erro Interno",
            description="Não foi possível completar a solicitação devido a um erro no bot.",
            color=C_RED,
        )
        fail_embed.add_field(
            name="🛑 Log de Erro",
            value=f"```python\n{str(e)}\n```",
            inline=False,
        )
        await interaction.edit_original_response(embed=fail_embed)


@bot.tree.command(
    name="upload",
    description="Subir uma NOVA aplicação para a Discloud (.zip)",
)
@app_commands.describe(
    file_attachment="Arquivo .zip da aplicação",
    project_id="ID do projeto para vincular no upload (opcional)",
)
async def upload(
    interaction: Interaction,
    file_attachment: discord.Attachment,
    project_id: Optional[str] = None,
):
    if not file_attachment.filename.endswith(".zip"):
        return await interaction.response.send_message(
            "❌ **Erro de Formato:** O arquivo precisa terminar em `.zip`.",
            ephemeral=True,
        )

    await interaction.response.defer()

    loading_embed = discord.Embed(
        title=f"{E_UPLOAD} Iniciando Upload",
        description="Preparando o ambiente para hospedar sua nova aplicação...",
        color=C_GOLD,
    )
    loading_embed.add_field(
        name="📂 Arquivo",
        value=f"`{file_attachment.filename}`",
        inline=True,
    )
    loading_embed.set_footer(
        text="Enviando para a Discloud... Aguarde.",
        icon_url="https://cdn.discordapp.com/emojis/1136665045474320455.gif",
    )

    await interaction.followup.send(embed=loading_embed)

    try:
        file_bytes = await file_attachment.read()
        result = await discloud_client.upload_app(
            file_bytes=file_bytes,
            filename=file_attachment.filename,
            project_id=project_id,
        )

        if result.status == "ok":
            success_embed = discord.Embed(
                title=f"{E_SUCCESS} Upload Realizado!",
                description=(
                    "Sua aplicação foi enviada e está sendo processada pela Discloud."
                ),
                color=C_GREEN,
            )

            msg_content = result.message

            # --- PADRÃO DIFF ---
            success_embed.add_field(
                name="📝 Detalhes da API",
                value=f"```diff\n+ {msg_content}\n```",
                inline=False,
            )
            success_embed.add_field(
                name="🚀 Próximos Passos",
                value=(
                    "Use o comando `/painel` para gerenciar, iniciar e ver os logs da sua nova aplicação."
                ),
                inline=False,
            )

            success_embed.set_footer(
                text="Discloud Manager • Hospedagem iniciada",
                icon_url=interaction.client.user.display_avatar.url,
            )
            success_embed.timestamp = datetime.now()

            await interaction.edit_original_response(embed=success_embed)
        else:
            error_embed = discord.Embed(
                title=f"{E_ERROR} Falha no Upload",
                description="A Discloud recusou o arquivo ou houve um erro de validação.",
                color=C_RED,
            )
            detail_text = result.message
            if result.logs:
                detail_text = f"{detail_text}\n\n{result.logs}"
            error_embed.add_field(
                name="🔍 Motivo",
                value=f"```yaml\n{detail_text[:980]}\n```",
                inline=False,
            )
            error_embed.set_footer(
                text="Verifique se o arquivo contém o discloud.config correto."
            )

            await interaction.edit_original_response(embed=error_embed)

    except Exception as e:
        fail_embed = discord.Embed(
            title=f"{E_WARN} Erro Interno",
            description="Ocorreu um erro inesperado ao tentar enviar o arquivo.",
            color=C_RED,
        )
        fail_embed.add_field(
            name="🛑 Log de Erro",
            value=f"```python\n{str(e)}\n```",
            inline=False,
        )
        await interaction.edit_original_response(embed=fail_embed)


if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)