"""Administrative login and tenant-scoped summary routes."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import ApiException
from app.repositories.admin import SqlAlchemyAdminRepository
from app.repositories.availability import SqlAlchemyAvailabilityRepository
from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.availability import AdminSiteSummary
from app.schemas.errors import ApiErrorResponse
from app.services.authentication import AuthenticationService

router = APIRouter(tags=["Administración"])
bearer_scheme = HTTPBearer(auto_error=False)


async def get_admin_repository(request: Request):
    repository = getattr(request.app.state, "admin_repository", None)
    if repository is None:
        engines = request.app.state.async_database_engines
        if engines is not None:
            repository = SqlAlchemyAdminRepository(
                engines.writer,
                active_user_statuses=request.app.state.settings.active_user_statuses,
            )
            request.app.state.admin_repository = repository
    if repository is None:
        raise ApiException(503, "DEPENDENCY_UNAVAILABLE", "La consulta administrativa no está configurada.")
    if hasattr(repository, "initialize"):
        await repository.initialize()
    return repository


async def get_read_repository(request: Request):
    repository = getattr(request.app.state, "availability_repository", None)
    if repository is None:
        engines = request.app.state.async_database_engines
        if engines is not None:
            settings = request.app.state.settings
            repository = SqlAlchemyAvailabilityRepository(
                engines.writer,
                stale_after_seconds=settings.stale_after_seconds,
                active_site_statuses=settings.active_site_statuses,
                active_sensor_statuses=settings.active_sensor_statuses,
            )
            request.app.state.availability_repository = repository
    if repository is None:
        raise ApiException(503, "DEPENDENCY_UNAVAILABLE", "La consulta administrativa no está configurada.")
    return repository


def authentication_service(request: Request, repository=None) -> AuthenticationService:
    secret_setting = request.app.state.settings.jwt_secret_key
    secret = secret_setting.get_secret_value() if secret_setting else ""
    if len(secret) < 32 or secret.lower().startswith(("replace_with", "change_me", "changeme")):
        raise ApiException(503, "AUTH_NOT_CONFIGURED", "La autenticación no está configurada.")
    selected_repository = repository or request.app.state.admin_repository
    service = getattr(request.app.state, "authentication_service", None)
    if service is None or service.repository is not selected_repository:
        service = AuthenticationService(
            selected_repository,
            secret,
            expires_minutes=request.app.state.settings.jwt_expire_minutes,
        )
        request.app.state.authentication_service = service
    return service


async def current_admin(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> dict[str, object]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise ApiException(401, "AUTH_REQUIRED", "Se requiere autenticación administrativa.")
    repository = await get_admin_repository(request)
    return authentication_service(request, repository).decode_admin_token(credentials.credentials)


async def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> dict[str, object]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise ApiException(401, "AUTH_REQUIRED", "Se requiere autenticación.")
    repository = await get_admin_repository(request)
    service = authentication_service(request, repository)
    try:
        claims = service.decode_admin_token(credentials.credentials)
    except ApiException as exc:
        if exc.status_code != 403:
            raise
        import jwt
        try:
            claims = jwt.decode(credentials.credentials, service.secret, algorithms=["HS256"])
        except jwt.PyJWTError as token_error:
            raise ApiException(401, "AUTH_INVALID", "Token inválido o vencido.") from token_error
        if not claims.get("sub") or not claims.get("client_id") or str(claims.get("role", "")).lower() != "operador":
            raise ApiException(403, "FORBIDDEN", "El perfil no tiene acceso.") from exc
    return claims


async def require_owned_site(sede_id: str, principal: dict[str, object], request: Request) -> None:
    repository = await get_admin_repository(request)
    if str(await repository.site_client_id(sede_id)) != str(principal["client_id"]):
        raise ApiException(403, "FORBIDDEN_SEDE", "No tiene acceso a esta sede.")


async def require_owned_zone(zona_id: str, principal: dict[str, object], request: Request) -> None:
    repository = await get_admin_repository(request)
    if str(await repository.zone_client_id(zona_id)) != str(principal["client_id"]):
        raise ApiException(403, "FORBIDDEN_ZONA", "No tiene acceso a esta zona.")


@router.post(
    "/auth/login",
    response_model=TokenResponse,
    summary="Inicia sesión como administrador",
    responses={
        401: {"model": ApiErrorResponse, "description": "Credenciales inválidas."},
        429: {"model": ApiErrorResponse, "description": "Demasiados intentos de inicio de sesión."},
        503: {"model": ApiErrorResponse, "description": "Autenticación o persistencia no configurada."},
    },
)
async def login(body: LoginRequest, request: Request) -> TokenResponse:
    repo = await get_admin_repository(request)
    service = authentication_service(request, repo)
    source = request.client.host if request.client else "unknown"
    rate_key = sha256(f"{source}:{body.email.lower()}".encode("utf-8")).hexdigest()
    limiter = request.app.state.login_attempt_limiter
    # Keep check, credential verification, and failure registration atomic for
    # concurrent requests served by this API process.
    async with request.app.state.login_lock:
        if limiter.is_limited(rate_key):
            raise ApiException(429, "AUTH_RATE_LIMITED", "Demasiados intentos. Intente más tarde.")
        try:
            token, expires_in = await service.login(body.email, body.password.get_secret_value())
        except ApiException as exc:
            if exc.code == "AUTH_INVALID":
                limiter.record_failure(rate_key)
            raise
        limiter.record_success(rate_key)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get(
    "/admin/sedes/{sede_id}/resumen",
    response_model=AdminSiteSummary,
    summary="Consulta el resumen administrativo de una sede propia",
    responses={
        401: {"model": ApiErrorResponse, "description": "Token ausente, inválido o vencido."},
        403: {"model": ApiErrorResponse, "description": "La sede pertenece a otro cliente."},
        404: {"model": ApiErrorResponse, "description": "Sede inexistente."},
        503: {"model": ApiErrorResponse, "description": "Persistencia no disponible."},
    },
)
async def admin_site_summary(
    sede_id: str,
    request: Request,
    principal: Annotated[dict[str, object], Depends(current_admin)],
) -> AdminSiteSummary:
    admin_repo = await get_admin_repository(request)
    availability_repo = await get_read_repository(request)
    if admin_repo is None or availability_repo is None:
        raise ApiException(503, "DEPENDENCY_UNAVAILABLE", "La consulta administrativa no está configurada.")

    site_client_id = await admin_repo.site_client_id(sede_id)
    if site_client_id is None:
        raise ApiException(404, "SEDE_NOT_FOUND", "No se encontró la sede.")
    if str(site_client_id) != str(principal["client_id"]):
        raise ApiException(403, "FORBIDDEN_SEDE", "No tiene acceso a esta sede.")

    occupancy = await availability_repo.site_occupancy(sede_id)
    if occupancy is None:
        raise ApiException(404, "SEDE_NOT_FOUND", "No se encontró la sede.")
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    event_count = await admin_repo.count_site_events_since(site_id=sede_id, since=since)
    return AdminSiteSummary(**occupancy.model_dump(), eventos_ultimas_24h=event_count)
