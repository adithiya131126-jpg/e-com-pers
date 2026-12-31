"""Request-local tenant/shop scope used by both data-store implementations."""

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class TenantScope:
    tenant_id: str
    shop_id: str | None = None


_scope: ContextVar[TenantScope | None] = ContextVar("streetlane_tenant_scope", default=None)


def current_scope() -> TenantScope | None:
    return _scope.get()


def set_scope(tenant_id: str | None, shop_id: str | None = None):
    return _scope.set(TenantScope(tenant_id, shop_id) if tenant_id else None)


def reset_scope(token) -> None:
    _scope.reset(token)
